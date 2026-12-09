"""End-to-end clearance analysis pipeline."""

from __future__ import annotations

import logging
import resource
import time
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np
import pandas as pd

from lpc.clustering import build_span_summaries
from lpc.conductors import build_conductor_segments
from lpc.config import Config
from lpc.crs import (
    choose_target_crs,
    ensure_projected_metric,
    format_crs_short,
    point_cloud_center_lonlat,
    reproject_gdf,
    reproject_points,
)
from lpc.distance import compute_clearances_arrays
from lpc.io_lidar import load_point_cloud
from lpc.io_vectors import load_power_lines
from lpc.report import build_report_markdown, flagged_points_to_frames, write_outputs
from lpc.validate import clip_powerlines_to_tile_footprint
from lpc.vegetation import select_vegetation_points
from lpc.viz import make_clearance_map, plot_worst_span

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PipelineResult:
    """Summary of a pipeline run."""

    output_dir: Path
    total_points: int
    vegetation_points: int
    evaluated_points: int
    flagged_points: int
    flagged_spans: int
    min_clearance_m: float | None
    vegetation_method: str
    vegetation_reason: str
    target_crs: str
    output_paths: dict[str, Path]
    spans_evaluated: int = 0
    density_pts_per_m2: float = 0.0
    vertical_units: str = "meters"
    runtime_s: float = 0.0
    peak_memory_mb: float = 0.0


def run_pipeline(cfg: Config) -> PipelineResult:
    """Run the full clearance pipeline using a validated :class:`Config`."""
    t0 = time.perf_counter()
    output_dir = Path(cfg.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    quality_findings: list[str] = []

    # --- Load inputs ---
    pc = load_point_cloud(
        cfg.point_cloud,
        source_crs_override=cfg.source_point_cloud_crs,
        vertical_units=cfg.vertical_units,
        bbox=cfg.bbox,
        max_points=cfg.max_points,
    )
    if abs(pc.vertical_scale_factor - 1.0) > 1e-12:
        quality_findings.append(
            f"Converted point cloud elevations from {pc.vertical_units_used} to meters "
            f"(factor={pc.vertical_scale_factor:.10f}; {pc.vertical_units_source})."
        )
    if pc.cropped_point_count is not None:
        quality_findings.append(
            f"Cropped point cloud to bbox {cfg.bbox}: {pc.cropped_point_count} of {pc.raw_point_count} raw points."
        )
    if pc.thinned_from_count is not None:
        quality_findings.append(
            f"Point-count guard applied (max_points={cfg.max_points}): thinned deterministically "
            f"from {pc.thinned_from_count} to {pc.n_points} points."
        )

    lines = load_power_lines(
        cfg.power_lines,
        source_crs=cfg.source_power_lines_crs,
        overpass_bbox=cfg.overpass_bounding_box,
        include_minor_lines=cfg.overpass_include_minor_lines,
        timeout_s=cfg.overpass_timeout_s,
        retries=cfg.overpass_retries,
    )

    # --- Choose target CRS (projected metric) ---
    sample_lon, sample_lat = point_cloud_center_lonlat(pc.x, pc.y, source_crs=pc.crs)
    target_crs = choose_target_crs(
        target_crs=cfg.target_crs,
        data_crs=pc.crs,
        sample_lon=sample_lon,
        sample_lat=sample_lat,
    )
    target_crs = ensure_projected_metric(target_crs, label="Target")
    target_crs_short = format_crs_short(target_crs)
    logger.info("Using target metric CRS: %s", target_crs_short)

    # --- Reproject ---
    x, y, z = reproject_points(pc.x, pc.y, pc.z, source_crs=pc.crs, target_crs=target_crs)
    lines_m = reproject_gdf(lines, target_crs)

    # Post-reprojection sanity/density report
    min_x, max_x = float(np.min(x)), float(np.max(x))
    min_y, max_y = float(np.min(y)), float(np.max(y))
    area_m2 = max((max_x - min_x) * (max_y - min_y), 0.0)
    density = (len(x) / area_m2) if area_m2 > 0 else 0.0
    logger.info(
        "Reprojected point cloud: %d points, density %.4f pts/m^2 over %.1f m^2, bounds x=[%.2f, %.2f] y=[%.2f, %.2f]",
        len(x),
        density,
        area_m2,
        min_x,
        max_x,
        min_y,
        max_y,
    )
    if density < 0.5:
        quality_findings.append(
            f"Low point density ({density:.3f} pts/m^2). Clearance screening may miss small vegetation."
        )
    if density > 200:
        quality_findings.append(
            f"Very high point density ({density:.2f} pts/m^2). Processing may be slow on large tiles."
        )

    # --- Check and clip power lines against tile footprint ---
    lines_m, overlap_stats = clip_powerlines_to_tile_footprint(
        lines_m,
        min_x=min_x,
        min_y=min_y,
        max_x=max_x,
        max_y=max_y,
        buffer_m=cfg.candidate_radius_m,
    )
    quality_findings.extend(overlap_stats.warnings)

    # --- Vegetation selection ---
    veg = select_vegetation_points(
        classification=pc.classification,
        vegetation_class_codes=cfg.vegetation_class_codes,
        x=x,
        y=y,
        z=z,
        ground_cell_size_m=cfg.ground_sample_cell_m,
        height_min_m=cfg.unclassified_veg_height_min_m,
        height_max_m=cfg.unclassified_veg_height_max_m,
        exclude_class_codes=cfg.hag_exclude_class_codes,
    )
    veg_mask = veg.mask
    veg_count = int(np.count_nonzero(veg_mask))
    if veg_count == 0:
        quality_findings.append("No vegetation points were selected; check class codes or HAG fallback settings.")

    veg_x, veg_y, veg_z = x[veg_mask], y[veg_mask], z[veg_mask]
    # Keep the original LAS class code aligned with each candidate point so the
    # report can break flagged points down by class (important for HAG fallback).
    veg_classification = pc.classification[veg_mask] if pc.classification is not None else None

    # --- Build 3D conductors ---
    segments = build_conductor_segments(
        lines_m,
        x=x,
        y=y,
        z=z,
        classification=pc.classification,
        assumed_conductor_height_m=cfg.assumed_conductor_height_m,
        sag_m=cfg.sag_m,
        target_crs=target_crs,
    )
    spans_evaluated = len({seg.span_id for seg in segments})
    quality_findings.append(
        "Conductor heights are approximated as ground + assumed height - constant mid-span sag (not engineering-grade)."
    )
    if veg.method != "classification":
        reason_detail = veg.reason.removeprefix("fallback: ")
        quality_findings.append(f"Vegetation selection used fallback: {reason_detail}.")

    # --- Compute clearances (vectorized) ---
    clearances = compute_clearances_arrays(
        veg_x=veg_x,
        veg_y=veg_y,
        veg_z=veg_z,
        segments=segments,
        candidate_radius_m=cfg.candidate_radius_m,
    )

    # --- Flag points below limit ---
    flagged_mask = clearances.distance_m < float(cfg.clearance_limit_m)
    if np.any(flagged_mask):
        f_pt_idx = clearances.point_index[flagged_mask]
        f_dist = clearances.distance_m[flagged_mask]
        flagged_input = pd.DataFrame(
            {
                "point_index": f_pt_idx,
                "span_id": clearances.span_id[flagged_mask],
                "line_id": clearances.line_id[flagged_mask],
                "distance_m": np.round(f_dist, 4),
                "clearance_limit_m": np.full(len(f_dist), float(cfg.clearance_limit_m)),
                "deficit_m": np.round(float(cfg.clearance_limit_m) - f_dist, 4),
                "x": veg_x[f_pt_idx],
                "y": veg_y[f_pt_idx],
                "z": veg_z[f_pt_idx],
                "conductor_z_m": np.round(clearances.conductor_z_m[flagged_mask], 4),
                "ground_elevation_m": np.round(clearances.ground_elevation_m[flagged_mask], 4),
                "span_length_m": np.round(clearances.span_length_m[flagged_mask], 4),
            }
        )
        if veg_classification is not None:
            flagged_input["classification"] = veg_classification[f_pt_idx].astype(int)
    else:
        flagged_input = pd.DataFrame()

    flagged_gdf, flagged_df = flagged_points_to_frames(
        results=flagged_input,
        target_crs=target_crs.to_string(),
    )

    # --- Cluster and rank spans ---
    span_summary_df = build_span_summaries(flagged_df, cluster_distance_m=cfg.cluster_distance_m)

    min_clearance: float | None = None
    if not flagged_df.empty:
        min_clearance = float(flagged_df["distance_m"].min())
    elif clearances.n_evaluated > 0:
        min_clearance = float(np.min(clearances.distance_m))

    # Breakdown of flagged points by original LAS classification code (if present).
    flagged_classification_counts: dict[int, int] = {}
    if not flagged_df.empty and "classification" in flagged_df.columns:
        class_values = flagged_df["classification"].dropna().astype(int)
        if not class_values.empty:
            flagged_classification_counts = {
                int(code): int(count)
                for code, count in class_values.value_counts().sort_index().items()
            }

    runtime_s = round(time.perf_counter() - t0, 2)
    peak_memory_mb = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)

    stats: dict[str, Any] = {
        "total_points": int(len(x)),
        "raw_point_count": pc.raw_point_count,
        "vegetation_points": veg_count,
        "spans_evaluated": spans_evaluated,
        "evaluated_points": clearances.n_evaluated,
        "flagged_points": int(len(flagged_df)),
        "flagged_spans": int(span_summary_df["span_id"].nunique()) if not span_summary_df.empty else 0,
        "min_clearance_m": round(min_clearance, 4) if min_clearance is not None else None,
        "vegetation_method": veg.method,
        "vegetation_reason": veg.reason,
        "density_pts_per_m2": round(density, 4),
        "raw_crs": pc.raw_crs_description,
        "vertical_units": pc.vertical_units_used,
        "vertical_scale_factor": pc.vertical_scale_factor,
        "runtime_s": runtime_s,
        "peak_memory_mb": peak_memory_mb,
        "flagged_classification_counts": flagged_classification_counts,
        "quality_findings": quality_findings,
    }

    config_summary = {
        "point_cloud": str(cfg.point_cloud),
        "power_lines": str(cfg.power_lines),
        "output_dir": str(cfg.output_dir),
        "target_crs": target_crs_short,
        "vertical_units": cfg.vertical_units,
        "bbox": cfg.bbox,
        "max_points": cfg.max_points,
        "clearance_limit_m": cfg.clearance_limit_m,
        "assumed_conductor_height_m": cfg.assumed_conductor_height_m,
        "sag_m": cfg.sag_m,
        "vegetation_class_codes": cfg.vegetation_class_codes,
        "candidate_radius_m": cfg.candidate_radius_m,
        "cluster_distance_m": cfg.cluster_distance_m,
        "overpass_bounding_box": cfg.overpass_bounding_box,
        "overpass_include_minor_lines": cfg.overpass_include_minor_lines,
    }

    # --- Visualizations ---
    map_path = make_clearance_map(
        power_lines_gdf=lines_m,
        flagged_gdf=flagged_gdf,
        clearance_limit_m=cfg.clearance_limit_m,
        out_path=output_dir / "clearance_map.html",
    )

    plot_path = plot_worst_span(
        span_summary_df=span_summary_df,
        flagged_df=flagged_df,
        segments=segments,
        clearance_limit_m=cfg.clearance_limit_m,
        out_path=output_dir / "worst_span_profile.png",
    )

    # --- Report ---
    report_md = build_report_markdown(
        config_summary=config_summary,
        stats=stats,
        span_summary_df=span_summary_df,
        output_paths={},  # filled after write
    )

    output_paths = write_outputs(
        output_dir=output_dir,
        flagged_gdf=flagged_gdf,
        flagged_df=flagged_df,
        span_summary_df=span_summary_df,
        report_md=report_md,
    )
    output_paths["map_html"] = map_path
    if plot_path is not None:
        output_paths["worst_span_plot"] = plot_path

    # Re-write report with actual output paths and updated runtime/memory
    stats["runtime_s"] = round(time.perf_counter() - t0, 2)
    stats["peak_memory_mb"] = round(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss / 1024.0, 1)
    report_md = build_report_markdown(
        config_summary=config_summary,
        stats=stats,
        span_summary_df=span_summary_df,
        output_paths=output_paths,
    )
    (output_dir / "report.md").write_text(report_md, encoding="utf-8")

    logger.info(
        "Pipeline complete in %.2fs (peak RSS %.1f MB). Flagged %d points across %d spans (%d spans evaluated). Min clearance: %s",
        stats["runtime_s"],
        stats["peak_memory_mb"],
        stats["flagged_points"],
        stats["flagged_spans"],
        spans_evaluated,
        stats["min_clearance_m"],
    )

    return PipelineResult(
        output_dir=output_dir,
        total_points=stats["total_points"],
        vegetation_points=stats["vegetation_points"],
        evaluated_points=stats["evaluated_points"],
        flagged_points=stats["flagged_points"],
        flagged_spans=stats["flagged_spans"],
        min_clearance_m=min_clearance,
        vegetation_method=veg.method,
        vegetation_reason=veg.reason,
        target_crs=target_crs_short,
        output_paths=output_paths,
        spans_evaluated=spans_evaluated,
        density_pts_per_m2=stats["density_pts_per_m2"],
        vertical_units=pc.vertical_units_used,
        runtime_s=stats["runtime_s"],
        peak_memory_mb=stats["peak_memory_mb"],
    )
