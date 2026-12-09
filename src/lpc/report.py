"""Report and output writers."""

from __future__ import annotations

import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import pandas as pd

logger = logging.getLogger(__name__)

# Common ASPRS LAS classification codes. Unknown/user-defined codes are labelled generically.
LAS_CLASS_DESCRIPTIONS: dict[int, str] = {
    0: "Never classified",
    1: "Unclassified",
    2: "Ground",
    3: "Low vegetation",
    4: "Medium vegetation",
    5: "High vegetation",
    6: "Building",
    7: "Low point (noise)",
    8: "Model key-point",
    9: "Water",
    10: "Rail",
    11: "Road surface",
    12: "Overlap points",
    13: "Wire guard",
    14: "Wire conductor",
    15: "Transmission tower",
    16: "Wire-structure connector",
    17: "Bridge deck",
    18: "High noise",
}

HAG_FALLBACK_WARNING = (
    "> **Warning — height-above-ground fallback:** This point cloud has no ASPRS "
    "vegetation classes (3/4/5), so candidate points were selected by height above "
    "ground. The flagged points below therefore include any non-ground point above "
    "the minimum height — buildings, poles, vehicles, bridge structures and other "
    "objects — not only vegetation. Treat these results as screening candidates, not "
    "confirmed vegetation encroachments."
)


def _las_class_description(code: int) -> str:
    """Return a readable description for a LAS classification code."""
    return LAS_CLASS_DESCRIPTIONS.get(int(code), f"Class {int(code)} (reserved/user-defined)")



def flagged_points_to_frames(
    *,
    results: list[dict[str, Any]] | pd.DataFrame,
    target_crs: str,
) -> tuple[gpd.GeoDataFrame, pd.DataFrame]:
    """Convert flagged point records (list of dicts or DataFrame) to GeoDataFrame + DataFrame."""
    empty_cols = [
        "point_index",
        "span_id",
        "line_id",
        "distance_m",
        "clearance_limit_m",
        "deficit_m",
        "x",
        "y",
        "z",
        "conductor_z_m",
        "ground_elevation_m",
        "span_length_m",
        "classification",
    ]
    if isinstance(results, pd.DataFrame):
        df = results.copy()
    elif not results:
        df = pd.DataFrame(columns=empty_cols)
    else:
        df = pd.DataFrame(results)

    if df.empty:
        empty_gdf = gpd.GeoDataFrame(
            df.reindex(columns=empty_cols),
            geometry=gpd.GeoSeries([], crs=target_crs),
            crs=target_crs,
        )
        return empty_gdf, df.reindex(columns=empty_cols)

    geometry = gpd.points_from_xy(df["x"], df["y"], df["z"])
    gdf = gpd.GeoDataFrame(df, geometry=geometry, crs=target_crs)
    plain = pd.DataFrame(gdf.drop(columns="geometry"))
    return gdf, plain


def write_outputs(
    *,
    output_dir: Path,
    flagged_gdf: gpd.GeoDataFrame,
    flagged_df: pd.DataFrame,
    span_summary_df: pd.DataFrame,
    report_md: str,
) -> dict[str, Path]:
    """Write GeoJSON, CSVs, and report markdown to the output directory."""
    output_dir = Path(output_dir)
    output_dir.mkdir(parents=True, exist_ok=True)

    paths: dict[str, Path] = {}

    flagged_geojson = output_dir / "flagged_points.geojson"
    # Write in WGS84 for portability if projected.
    out_gdf = flagged_gdf
    if out_gdf.crs is not None:
        try:
            out_gdf = out_gdf.to_crs(4326)
        except Exception:
            logger.warning("Could not reproject flagged points to WGS84 for GeoJSON; writing in source CRS.")
    out_gdf.to_file(flagged_geojson, driver="GeoJSON")
    paths["flagged_points_geojson"] = flagged_geojson

    flagged_csv = output_dir / "flagged_points.csv"
    flagged_df.to_csv(flagged_csv, index=False)
    paths["flagged_points_csv"] = flagged_csv

    summary_csv = output_dir / "span_summary.csv"
    span_summary_df.to_csv(summary_csv, index=False)
    paths["span_summary_csv"] = summary_csv

    report_path = output_dir / "report.md"
    report_path.write_text(report_md, encoding="utf-8")
    paths["report_md"] = report_path

    logger.info("Wrote outputs to %s", output_dir)
    return paths


def build_report_markdown(
    *,
    config_summary: dict[str, Any],
    stats: dict[str, Any],
    span_summary_df: pd.DataFrame,
    output_paths: dict[str, Path],
) -> str:
    """Build a Markdown report with counts, parameters, findings, and limitations."""
    hag_fallback = stats.get("vegetation_method") == "height_above_ground"
    lines: list[str] = []
    lines.append("# LiDAR Power-Line Clearance Report")
    lines.append("")
    lines.append("## Summary")
    lines.append("")
    lines.append(f"- Point cloud: `{config_summary.get('point_cloud', '')}`")
    lines.append(f"- Power lines: `{config_summary.get('power_lines', '')}`")
    if stats.get("raw_crs"):
        lines.append(f"- Source point cloud CRS: `{stats['raw_crs']}`")
    lines.append(f"- Target CRS (metric): `{config_summary.get('target_crs', '')}`")
    if stats.get("vertical_units"):
        lines.append(f"- Vertical units: `{stats['vertical_units']}` (scale to m: {stats.get('vertical_scale_factor', 1.0)})")
    lines.append(f"- Clearance limit: **{config_summary.get('clearance_limit_m')} m**")
    lines.append(f"- Assumed conductor height above ground: **{config_summary.get('assumed_conductor_height_m')} m**")
    lines.append(f"- Assumed sag at mid-span: **{config_summary.get('sag_m')} m**")
    lines.append(f"- Vegetation selection method: **{stats.get('vegetation_method', '')}**")
    lines.append("")
    if hag_fallback:
        lines.append(HAG_FALLBACK_WARNING)
        lines.append("")

    lines.append("## Counts")
    lines.append("")
    if hag_fallback:
        lines.append(
            "- Candidate points selected for screening (HAG fallback; may include "
            f"non-vegetation): {stats.get('vegetation_points', 0)}"
        )
    else:
        lines.append(f"- Vegetation candidate points: {stats.get('vegetation_points', 0)}")
    lines.append(f"- Total points loaded (in analysis): {stats.get('total_points', 0)}")
    if stats.get("raw_point_count") and stats.get("raw_point_count") != stats.get("total_points"):
        lines.append(f"- Raw point count in file: {stats['raw_point_count']}")
    lines.append(f"- Point density: {stats.get('density_pts_per_m2', 0)} pts/m^2")
    lines.append(f"- Spans evaluated: {stats.get('spans_evaluated', 0)}")
    lines.append(f"- Points evaluated near conductors: {stats.get('evaluated_points', 0)}")
    lines.append(f"- Flagged points (below clearance limit): {stats.get('flagged_points', 0)}")
    lines.append(f"- Flagged spans: {stats.get('flagged_spans', 0)}")
    lines.append(f"- Minimum clearance found: {stats.get('min_clearance_m', 'n/a')}")
    if stats.get("runtime_s") is not None:
        lines.append(f"- Pipeline runtime: {stats['runtime_s']} s")
    if stats.get("peak_memory_mb") is not None:
        lines.append(f"- Peak RSS memory: {stats['peak_memory_mb']} MB")
    lines.append("")

    lines.append("## Flagged Points by LAS Classification")
    lines.append("")
    class_counts = stats.get("flagged_classification_counts") or {}
    if class_counts:
        lines.append("| LAS class | Description | Flagged points |")
        lines.append("| --- | --- | --- |")
        for code, count in sorted(class_counts.items()):
            lines.append(f"| {int(code)} | {_las_class_description(int(code))} | {int(count)} |")
        if hag_fallback:
            lines.append("")
            lines.append(
                "These are flagged points by original LAS class code. Because this run used the "
                "height-above-ground fallback, a class code such as 1 (Unclassified) or 6 "
                "(Building) can still be present and is **not** proof that the point is vegetation."
            )
    else:
        lines.append(
            "No LAS classification codes were available for the flagged points, so a class "
            "breakdown cannot be reported."
        )
    lines.append("")

    lines.append("## Data Quality Findings")
    lines.append("")
    for item in stats.get("quality_findings", []):
        lines.append(f"- {item}")
    if not stats.get("quality_findings"):
        lines.append("- No major data quality issues detected by automated checks.")
    lines.append("")

    lines.append("## Parameters")
    lines.append("")
    for k, v in config_summary.items():
        lines.append(f"- `{k}`: {v}")
    lines.append("")

    lines.append("## Top Flagged Spans")
    lines.append("")
    if span_summary_df.empty:
        lines.append("No spans were flagged below the clearance limit.")
    else:
        show = span_summary_df.head(10)
        cols = [
            "rank",
            "span_id",
            "line_id",
            "min_clearance_m",
            "mean_clearance_m",
            "flagged_point_count",
            "cluster_count",
            "span_length_m",
        ]
        lines.append("| " + " | ".join(cols) + " |")
        lines.append("| " + " | ".join(["---"] * len(cols)) + " |")
        for _, row in show.iterrows():
            vals = []
            for c in cols:
                v = row.get(c, "")
                if isinstance(v, float):
                    vals.append(f"{v:.3f}")
                else:
                    vals.append(str(v))
            lines.append("| " + " | ".join(vals) + " |")
    lines.append("")

    lines.append("## Outputs")
    lines.append("")
    for name, path in output_paths.items():
        lines.append(f"- `{name}`: `{path}`")
    lines.append("")

    lines.append("## Limitations")
    lines.append("")
    lines.append("- Power-line geometries from OSM/GeoJSON usually have no conductor height; heights are modeled as `ground + assumed_conductor_height_m - sag`.")
    lines.append("- Sag is a simple constant mid-span dip, not a physics-based catenary and not temperature/loading dependent.")
    lines.append("- This is a screening tool, not an engineering-grade clearance survey or regulatory compliance determination.")
    lines.append("- Point cloud Z is treated as-is (no vertical datum transformation).")
    if hag_fallback:
        lines.append(
            "- Vegetation was **not** classified in this tile. The height-above-ground fallback "
            "treats any non-ground point above the minimum height as a candidate, so flagged "
            "points may be buildings, poles, vehicles, bridge structures or other non-vegetation "
            "objects. Review before acting."
        )
    else:
        lines.append(
            "- Vegetation selection relies on ASPRS vegetation class codes; misclassified or "
            "unclassified points in the source data will affect results."
        )
    lines.append("- Results are screening-level and have not been field-verified.")
    lines.append("- Large tiles may require more memory/time; the demo is sized for quick local runs.")
    lines.append("- Overpass data is community-contributed and may be incomplete or inaccurate.")
    lines.append("")

    return "\n".join(lines) + "\n"
