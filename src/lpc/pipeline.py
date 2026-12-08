"""End-to-end clearance analysis pipeline."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import numpy as np

from lpc.clustering import build_span_summaries
from lpc.conductors import build_conductor_segments
from lpc.config import Config
from lpc.crs import (
    choose_target_crs,
    ensure_projected_metric,
    point_cloud_center_lonlat,
    reproject_gdf,
    reproject_points,
)
from lpc.distance import compute_clearances
from lpc.io_lidar import load_point_cloud
from lpc.io_vectors import load_power_lines
from lpc.report import build_report_markdown, flagged_points_to_frames, write_outputs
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


def run_pipeline(cfg: Config) -> PipelineResult:
    """Run the full clearance pipeline using a validated :class:`Config`."""
    output_dir = Path(cfg.output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    quality_findings: list[str] = []

    # --- Load inputs ---
    pc = load_point_cloud(cfg.point_cloud, source_crs_override=cfg.source_point_cloud_crs)
    lines = load_power_lines(
        cfg.power_lines,
        source_crs=cfg.source_power_lines_crs,
        overpass_bbox=cfg.overpass_bounding_box,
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
    logger.info("Using target metric CRS: %s", target_crs.to_string())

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
    )
    veg_mask = veg.mask
    veg_count = int(np.count_nonzero(veg_mask))
    if veg_count == 0:
        quality_findings.append("No vegetation points were selected; check class codes or HAG fallback settings.")

    veg_x, veg_y, veg_z = x[veg_mask], y[veg_mask], z[veg_mask]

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
    quality_findings.append(
        "Conductor heights are approximated as ground + assumed height - constant mid-span sag (not engineering-grade)."
    )
    if veg.method != "classification":
        quality_findings.append(f"Vegetation selection used fallback: {veg.reason}.")

    # --- Compute clearances ---
    clearances = compute_clearances(
        veg_x=veg_x,
        veg_y=veg_y,
        veg_z=veg_z,
        segments=segments,
        candidate_radius_m=cfg.candidate_radius_m,
    )

    # --- Flag points below limit ---
    flagged_records: list[dict[str, Any]] = []
    for r in clearances:
        if r.distance_m < cfg.clearance_limit_m:
            flagged_records.append(
                {
                    "point_index": r.point_index,
                    "span_id": r.span_id,
                    "line_id": r.line_id,
                    "distance_m": round(r.distance_m, 4),
                    "clearance_limit_m": float(cfg.clearance_limit_m),
                    "deficit_m": round(float(cfg.clearance_limit_m - r.distance_m), 4),
                    "x": float(veg_x[r.point_index]),
                    "y": float(veg_y[r.point_index]),
                    "z": float(veg_z[r.point_index]),
                    "conductor_z_m": round(r.conductor_z_m, 4),
                    "ground_elevation_m": round(r.ground_elevation_m, 4),
                    "span_length_m": round(r.span_length_m, 4),
                }
            )

    flagged_gdf, flagged_df = flagged_points_to_frames(
        results=flagged_records,
        target_crs=target_crs.to_string(),
    )

    # --- Cluster and rank spans ---
    span_summary_df = build_span_summaries(flagged_df, cluster_distance_m=cfg.cluster_distance_m)

    min_clearance: float | None = None
    if not flagged_df.empty:
        min_clearance = float(flagged_df["distance_m"].min())
    elif clearances:
        min_clearance = float(min(r.distance_m for r in clearances))

    stats: dict[str, Any] = {
        "total_points": int(len(x)),
        "vegetation_points": veg_count,
        "evaluated_points": int(len(clearances)),
        "flagged_points": int(len(flagged_df)),
        "flagged_spans": int(span_summary_df["span_id"].nunique()) if not span_summary_df.empty else 0,
        "min_clearance_m": round(min_clearance, 4) if min_clearance is not None else None,
        "vegetation_method": veg.method,
        "vegetation_reason": veg.reason,
        "density_pts_per_m2": round(density, 4),
        "quality_findings": quality_findings,
    }

    config_summary = {
        "point_cloud": str(cfg.point_cloud),
        "power_lines": str(cfg.power_lines),
        "output_dir": str(cfg.output_dir),
        "target_crs": target_crs.to_string(),
        "clearance_limit_m": cfg.clearance_limit_m,
        "assumed_conductor_height_m": cfg.assumed_conductor_height_m,
        "sag_m": cfg.sag_m,
        "vegetation_class_codes": cfg.vegetation_class_codes,
        "candidate_radius_m": cfg.candidate_radius_m,
        "cluster_distance_m": cfg.cluster_distance_m,
        "overpass_bounding_box": cfg.overpass_bounding_box,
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

    # Re-write report with actual output paths
    report_md = build_report_markdown(
        config_summary=config_summary,
        stats=stats,
        span_summary_df=span_summary_df,
        output_paths=output_paths,
    )
    (output_dir / "report.md").write_text(report_md, encoding="utf-8")

    logger.info(
        "Pipeline complete. Flagged %d points across %d spans. Min clearance: %s",
        stats["flagged_points"],
        stats["flagged_spans"],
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
        target_crs=target_crs.to_string(),
        output_paths=output_paths,
    )
