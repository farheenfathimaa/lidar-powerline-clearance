"""Build 3D conductor segments from 2D power-line geometries.

This module applies a deliberately simple conductor height model:
- conductor height = ground_elevation_under_line + assumed_conductor_height_m
- sag is applied as a constant dip at mid-span (sag_m), linearly interpolated

This is an approximation for screening, not an engineering-grade catenary or
clearance model. Real conductor height depends on structure heights, span
tension, temperature, loading, and design rules.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass

import geopandas as gpd
import numpy as np
from pyproj import CRS
from scipy.spatial import cKDTree

from lpc.crs import ensure_projected_metric

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ConductorSegment3D:
    """A 3D conductor segment (possibly split into sub-segments for sag)."""

    span_id: int
    line_id: str
    p1: np.ndarray  # (3,)
    p2: np.ndarray  # (3,)
    ground_elevation_m: float
    conductor_top_z_m: float
    span_length_m: float


def _build_ground_tree(
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    classification: np.ndarray | None,
) -> tuple[cKDTree, np.ndarray]:
    """Build a KD-tree over ground points for elevation lookup."""
    if classification is not None:
        ground_mask = classification.astype(int) == 2
        if np.count_nonzero(ground_mask) >= 10:
            gx, gy, gz = x[ground_mask], y[ground_mask], z[ground_mask]
            logger.info("Using %d ground-class points for conductor ground elevation.", len(gz))
            return cKDTree(np.column_stack([gx, gy])), gz

    # Fallback: use a thinned sample of all points (min-z per coarse cell would be better,
    # but for simplicity sample all; for big clouds the pipeline thins earlier if needed).
    # Use every Nth point if very large.
    n = len(x)
    if n > 200_000:
        step = max(1, n // 200_000)
        idx = np.arange(0, n, step)
        gx, gy, gz = x[idx], y[idx], z[idx]
        logger.info("Using thinned point sample (%d of %d) for ground elevation lookup.", len(gz), n)
    else:
        gx, gy, gz = x, y, z
        logger.info("Using %d points (no ground class) for ground elevation lookup.", len(gz))
    return cKDTree(np.column_stack([gx, gy])), gz


def ground_elevation_at_points(
    tree: cKDTree,
    ground_z: np.ndarray,
    xy: np.ndarray,
    *,
    k: int = 5,
) -> np.ndarray:
    """Estimate ground elevation at XY points using mean of k nearest ground points."""
    if len(ground_z) == 0:
        raise ValueError("No ground points available for elevation lookup.")
    k = min(max(1, k), len(ground_z))
    distances, indices = tree.query(xy, k=k)
    if k == 1:
        return ground_z[np.asarray(indices).reshape(-1)]
    indices = np.asarray(indices)
    # Use inverse-distance weighted mean for a slightly smoother estimate.
    distances = np.asarray(distances, dtype=float)
    weights = 1.0 / np.maximum(distances, 0.1)
    z_vals = ground_z[indices]
    return np.sum(z_vals * weights, axis=1) / np.sum(weights, axis=1)


def build_conductor_segments(
    lines_gdf: gpd.GeoDataFrame,
    *,
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    classification: np.ndarray | None,
    assumed_conductor_height_m: float,
    sag_m: float,
    target_crs: CRS,
) -> list[ConductorSegment3D]:
    """Convert 2D power-line geometries into 3D conductor segments.

    Each LineString is split into its coordinate-pair spans. Each span gets a
    3D model with a constant sag dip at mid-span:
        start/end Z = ground + assumed_conductor_height_m
        mid Z       = ground_mid + assumed_conductor_height_m - sag_m

    The span is represented as two 3D segments (start-mid, mid-end) so the
    distance calculation can see the sag.
    """
    ensure_projected_metric(target_crs, label="Target")
    if assumed_conductor_height_m <= 0:
        raise ValueError("assumed_conductor_height_m must be > 0")
    if sag_m < 0:
        raise ValueError("sag_m must be >= 0")
    if sag_m >= assumed_conductor_height_m:
        raise ValueError("sag_m must be smaller than assumed_conductor_height_m")

    tree, ground_z = _build_ground_tree(x, y, z, classification)

    segments: list[ConductorSegment3D] = []
    span_id = 0
    for row_idx, row in lines_gdf.reset_index(drop=True).iterrows():
        geom = row.geometry
        if geom is None or geom.is_empty:
            continue
        if geom.geom_type == "MultiLineString":
            lines = list(geom.geoms)
        elif geom.geom_type == "LineString":
            lines = [geom]
        else:
            continue
        line_id = str(row.get("id", row.get("osm_id", row_idx)))
        for line in lines:
            coords = list(line.coords)
            for i in range(len(coords) - 1):
                p1_xy = np.array(coords[i][:2], dtype=float)
                p2_xy = np.array(coords[i + 1][:2], dtype=float)
                span_length = float(np.linalg.norm(p2_xy - p1_xy))
                if span_length < 0.5:
                    # Degenerate span; skip but log.
                    logger.debug("Skipping degenerate span (length=%.3fm).", span_length)
                    continue

                mid_xy = (p1_xy + p2_xy) / 2.0
                sample_xy = np.vstack([p1_xy, p2_xy, mid_xy])
                g1, g2, gmid = ground_elevation_at_points(tree, ground_z, sample_xy, k=5)

                # Conductor attachment/top height at ends; sag at mid-span.
                z1 = float(g1 + assumed_conductor_height_m)
                z2 = float(g2 + assumed_conductor_height_m)
                zmid = float(gmid + assumed_conductor_height_m - sag_m)

                # Avoid conductor dipping below ground in pathological cases.
                min_allowed_mid = float(gmid + 1.0)
                if zmid < min_allowed_mid:
                    logger.warning(
                        "Span %s had sag dipping too low (%.2fm); clamping to %.2fm above ground.",
                        span_id,
                        zmid - gmid,
                        min_allowed_mid - gmid,
                    )
                    zmid = min_allowed_mid

                p_start = np.array([p1_xy[0], p1_xy[1], z1], dtype=float)
                p_mid = np.array([mid_xy[0], mid_xy[1], zmid], dtype=float)
                p_end = np.array([p2_xy[0], p2_xy[1], z2], dtype=float)
                ground_mean = float((g1 + g2 + gmid) / 3.0)
                conductor_top = float(max(z1, z2))

                # Two sub-segments to represent sag.
                segments.append(
                    ConductorSegment3D(
                        span_id=span_id,
                        line_id=line_id,
                        p1=p_start,
                        p2=p_mid,
                        ground_elevation_m=ground_mean,
                        conductor_top_z_m=conductor_top,
                        span_length_m=span_length,
                    )
                )
                segments.append(
                    ConductorSegment3D(
                        span_id=span_id,
                        line_id=line_id,
                        p1=p_mid,
                        p2=p_end,
                        ground_elevation_m=ground_mean,
                        conductor_top_z_m=conductor_top,
                        span_length_m=span_length,
                    )
                )
                span_id += 1

    if not segments:
        raise ValueError("No valid conductor segments could be built from the power-line layer.")
    logger.info("Built %d 3D conductor sub-segments across %d spans.", len(segments), span_id)
    return segments
