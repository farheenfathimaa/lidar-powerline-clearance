"""Visualization outputs: Folium map and matplotlib plots."""

from __future__ import annotations

import logging
from pathlib import Path

import folium
import geopandas as gpd
import matplotlib

matplotlib.use("Agg")  # headless-safe
import matplotlib.pyplot as plt  # noqa: E402
import numpy as np  # noqa: E402
import pandas as pd  # noqa: E402

from lpc.conductors import ConductorSegment3D

logger = logging.getLogger(__name__)


def _safe_to_wgs84(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    if gdf.empty:
        if gdf.crs is None:
            return gdf.set_crs(4326)
        return gdf.to_crs(4326)
    if gdf.crs is None:
        raise ValueError("Cannot map GeoDataFrame without CRS.")
    return gdf.to_crs(4326)


def make_clearance_map(
    *,
    power_lines_gdf: gpd.GeoDataFrame,
    flagged_gdf: gpd.GeoDataFrame,
    clearance_limit_m: float,
    out_path: Path,
) -> Path:
    """Create an interactive Folium HTML map.

    Power lines are drawn in blue. Flagged points are colored by clearance
    distance (red = closest, yellow/green = nearer the limit).
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    lines_wgs = _safe_to_wgs84(power_lines_gdf)
    flagged_wgs = _safe_to_wgs84(flagged_gdf) if not flagged_gdf.empty else flagged_gdf

    # Center map
    if not flagged_wgs.empty:
        center = [float(flagged_wgs.geometry.y.mean()), float(flagged_wgs.geometry.x.mean())]
        zoom = 17
    elif not lines_wgs.empty:
        b = lines_wgs.total_bounds
        center = [(b[1] + b[3]) / 2, (b[0] + b[2]) / 2]
        zoom = 16
    else:
        center = [0.0, 0.0]
        zoom = 2

    m = folium.Map(location=center, zoom_start=zoom, control_scale=True, tiles="OpenStreetMap")

    # Power lines
    if not lines_wgs.empty:
        folium.GeoJson(
            lines_wgs[["geometry"]].to_json(),
            name="Power lines",
            style_function=lambda _: {"color": "#1f77b4", "weight": 3, "opacity": 0.9},
            tooltip=folium.GeoJsonTooltip(fields=[], aliases=[]),
        ).add_to(m)

    # Flagged points
    if not flagged_wgs.empty:
        min_d = float(flagged_wgs["distance_m"].min())
        max_d = float(flagged_wgs["distance_m"].max())
        if max_d == min_d:
            max_d = min_d + 1e-6
        cmap = plt.get_cmap("RdYlGn")

        def color_for_distance(d: float) -> str:
            # Normalize so 0 (bad) -> red, clearance_limit (less bad) -> green
            t = (float(d) - 0.0) / max(clearance_limit_m, 1e-6)
            t = min(max(t, 0.0), 1.0)
            rgba = cmap(t)
            return matplotlib.colors.to_hex(rgba)

        fg = folium.FeatureGroup(name="Flagged points (colored by clearance)", show=True)
        for _, row in flagged_wgs.iterrows():
            d = float(row["distance_m"])
            color = color_for_distance(d)
            popup = folium.Popup(
                html=(
                    f"<b>Flagged point</b><br>"
                    f"distance: {d:.2f} m<br>"
                    f"limit: {clearance_limit_m:.2f} m<br>"
                    f"span_id: {row.get('span_id', '')}<br>"
                    f"z: {float(row.get('z', np.nan)):.2f} m"
                ),
                max_width=300,
            )
            folium.CircleMarker(
                location=[float(row.geometry.y), float(row.geometry.x)],
                radius=4,
                color=color,
                weight=1,
                fill=True,
                fill_color=color,
                fill_opacity=0.8,
                popup=popup,
            ).add_to(fg)
        fg.add_to(m)

        # Add a simple legend
        legend_html = f"""
        <div style="position: fixed; bottom: 30px; left: 30px; z-index: 1000; background: white;
                    padding: 10px; border: 1px solid #999; font-size: 13px;">
          <b>Clearance (m)</b><br>
          <span style="color:#d73027;">&#9679;</span> near 0 (worst)<br>
          <span style="color:#fc8d59;">&#9679;</span> low<br>
          <span style="color:#fee08b;">&#9679;</span> medium<br>
          <span style="color:#1a9850;">&#9679;</span> near limit ({clearance_limit_m:.1f} m)
        </div>
        """
        m.get_root().html.add_child(folium.Element(legend_html))
    else:
        legend_html = """
        <div style="position: fixed; bottom: 30px; left: 30px; z-index: 1000; background: white;
                    padding: 10px; border: 1px solid #999; font-size: 13px;">
          <b>No points flagged</b><br>All evaluated points are above the clearance limit.
        </div>
        """
        m.get_root().html.add_child(folium.Element(legend_html))

    folium.LayerControl().add_to(m)
    m.save(str(out_path))
    logger.info("Wrote map: %s", out_path)
    return out_path


def plot_worst_span(
    *,
    span_summary_df: pd.DataFrame,
    flagged_df: pd.DataFrame,
    segments: list[ConductorSegment3D],
    clearance_limit_m: float,
    out_path: Path,
) -> Path | None:
    """Create a profile/plan plot for the worst (lowest-clearance) span.

    Returns the output path, or ``None`` if there is no flagged span to plot.
    """
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)

    if span_summary_df.empty:
        logger.info("No flagged spans to plot.")
        return None

    worst = span_summary_df.iloc[0]
    span_id = int(worst["span_id"])

    segs = [s for s in segments if s.span_id == span_id]
    if not segs:
        logger.warning("No conductor segments found for worst span_id=%s", span_id)
        return None

    # Reconstruct the span polyline in 3D (start, mid, end)
    # segs are [start-mid, mid-end]
    # Sort by distance from an anchor to be safe
    pts3 = [segs[0].p1, segs[0].p2]
    for s in segs[1:]:
        pts3.append(s.p2)
    # Deduplicate consecutive
    poly = [pts3[0]]
    for p in pts3[1:]:
        if np.linalg.norm(p - poly[-1]) > 1e-6:
            poly.append(p)
    poly = np.array(poly, dtype=float)

    # Distance along span (planar)
    dxy = np.linalg.norm(np.diff(poly[:, :2], axis=0), axis=1)
    s_along = np.concatenate([[0.0], np.cumsum(dxy)])

    # Flagged points for this span
    span_pts = flagged_df[flagged_df["span_id"] == span_id].copy()

    fig, axes = plt.subplots(1, 2, figsize=(13, 5))

    # --- Profile view (distance along span vs Z) ---
    ax = axes[0]
    ax.plot(s_along, poly[:, 2], color="#1f77b4", linewidth=2, label="Conductor (modeled)")
    ax.scatter(s_along, poly[:, 2], color="#1f77b4", s=20, zorder=3)

    # Ground reference (approx from segment metadata)
    ground = float(segs[0].ground_elevation_m)
    ax.axhline(ground, color="#8c564b", linestyle="--", linewidth=1, label=f"Approx. ground ({ground:.1f} m)")
    ax.axhline(
        ground + float(segs[0].conductor_top_z_m - ground),
        color="#1f77b4",
        linestyle=":",
        linewidth=0.8,
        alpha=0.4,
    )

    if not span_pts.empty:
        # Project flagged points onto span axis for profile plotting
        p0 = poly[0, :2]
        p1 = poly[-1, :2]
        v = p1 - p0
        vlen2 = float(np.dot(v, v))
        if vlen2 > 0:
            proj = ((span_pts[["x", "y"]].to_numpy(dtype=float) - p0) @ v) / vlen2
            proj_s = proj * float(s_along[-1])
        else:
            proj_s = np.zeros(len(span_pts))
        colors = span_pts["distance_m"].to_numpy(dtype=float)
        sc = ax.scatter(
            proj_s,
            span_pts["z"].to_numpy(dtype=float),
            c=colors,
            cmap="RdYlGn",
            vmin=0,
            vmax=clearance_limit_m,
            s=25,
            edgecolor="k",
            linewidth=0.3,
            label="Flagged vegetation",
            zorder=4,
        )
        cbar = fig.colorbar(sc, ax=ax, fraction=0.046, pad=0.04)
        cbar.set_label("Clearance (m)")

    ax.set_title(f"Profile: worst span {span_id} (min clearance {float(worst['min_clearance_m']):.2f} m)")
    ax.set_xlabel("Distance along span (m)")
    ax.set_ylabel("Elevation Z (m)")
    ax.legend(loc="best", fontsize=8)
    ax.grid(True, alpha=0.3)

    # --- Plan view ---
    ax2 = axes[1]
    ax2.plot(poly[:, 0], poly[:, 1], color="#1f77b4", linewidth=2, label="Conductor (plan)")
    ax2.scatter(poly[:, 0], poly[:, 1], color="#1f77b4", s=20, zorder=3)
    if not span_pts.empty:
        sc2 = ax2.scatter(
            span_pts["x"].to_numpy(dtype=float),
            span_pts["y"].to_numpy(dtype=float),
            c=span_pts["distance_m"].to_numpy(dtype=float),
            cmap="RdYlGn",
            vmin=0,
            vmax=clearance_limit_m,
            s=20,
            edgecolor="k",
            linewidth=0.2,
            label="Flagged vegetation",
        )
        fig.colorbar(sc2, ax=ax2, fraction=0.046, pad=0.04, label="Clearance (m)")
    ax2.set_title("Plan view")
    ax2.set_xlabel("X (m)")
    ax2.set_ylabel("Y (m)")
    ax2.set_aspect("equal", adjustable="box")
    ax2.legend(loc="best", fontsize=8)
    ax2.grid(True, alpha=0.3)

    fig.tight_layout()
    fig.savefig(out_path, dpi=150)
    plt.close(fig)
    logger.info("Wrote worst-span plot: %s", out_path)
    return out_path
