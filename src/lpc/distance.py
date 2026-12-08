"""3D point-to-segment distance calculations (vectorised NumPy)."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

from lpc.conductors import ConductorSegment3D

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class ClearanceResult:
    """Per-point clearance result (for points that were evaluated)."""

    point_index: int  # index into the vegetation arrays
    span_id: int
    line_id: str
    distance_m: float
    conductor_z_m: float  # z of closest point on conductor
    ground_elevation_m: float
    span_length_m: float


def point_to_segment_distance_3d(
    points: np.ndarray,
    a: np.ndarray,
    b: np.ndarray,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Compute shortest 3D distance from points to segment AB.

    Parameters
    ----------
    points:
        Array of shape ``(N, 3)``.
    a, b:
        Segment endpoints, shape ``(3,)``.

    Returns
    -------
    distances:
        ``(N,)`` shortest distances in the same units as inputs.
    t:
        ``(N,)`` clamped segment parameters in [0, 1].
    closest:
        ``(N, 3)`` closest points on the segment.
    """
    pts = np.asarray(points, dtype=float)
    if pts.ndim != 2 or pts.shape[1] != 3:
        raise ValueError("points must have shape (N, 3)")
    a = np.asarray(a, dtype=float).reshape(3)
    b = np.asarray(b, dtype=float).reshape(3)

    ab = b - a
    ab2 = float(np.dot(ab, ab))
    if ab2 == 0.0:
        # Degenerate segment: distance to point a.
        diff = pts - a
        dist = np.linalg.norm(diff, axis=1)
        t = np.zeros(len(pts), dtype=float)
        closest = np.repeat(a[None, :], len(pts), axis=0)
        return dist, t, closest

    ap = pts - a  # (N,3)
    t = (ap @ ab) / ab2
    t_clamped = np.clip(t, 0.0, 1.0)
    closest = a + t_clamped[:, None] * ab
    dist = np.linalg.norm(pts - closest, axis=1)
    return dist, t_clamped, closest


def compute_clearances(
    *,
    veg_x: np.ndarray,
    veg_y: np.ndarray,
    veg_z: np.ndarray,
    segments: list[ConductorSegment3D],
    candidate_radius_m: float,
) -> list[ClearanceResult]:
    """Compute minimum clearance per vegetation point across nearby segments.

    Uses a 2D cKDTree over vegetation XY to select candidates near each segment,
    then computes exact 3D point-to-segment distance for those candidates.

    Returns one :class:`ClearanceResult` per vegetation point that was within the
    candidate radius of any segment, keeping the minimum distance found.
    """
    n = len(veg_x)
    if n == 0:
        logger.warning("No vegetation points to evaluate for clearance.")
        return []
    if not segments:
        raise ValueError("No conductor segments provided.")

    veg_xy = np.column_stack([veg_x, veg_y])
    tree = cKDTree(veg_xy)

    # Track best (minimum) distance per vegetation point index.
    best: dict[int, ClearanceResult] = {}

    for seg in segments:
        # Query radius covers full segment: distance from midpoint to either end + buffer.
        mid = (seg.p1 + seg.p2) / 2.0
        half_len = float(np.linalg.norm(seg.p2 - seg.p1) / 2.0)
        radius = float(candidate_radius_m + half_len)
        candidate_idxs = tree.query_ball_point(mid[:2], r=radius)
        if not candidate_idxs:
            continue

        idx = np.asarray(candidate_idxs, dtype=int)
        pts = np.column_stack([veg_x[idx], veg_y[idx], veg_z[idx]])
        distances, _t, closest = point_to_segment_distance_3d(pts, seg.p1, seg.p2)

        # Keep only those truly within the 2D/3D candidate radius of the segment.
        # (the ball query was generous; this is cheap and keeps results local)
        within = distances <= (candidate_radius_m + half_len)
        for local_i in np.where(within)[0]:
            pi = int(idx[local_i])
            d = float(distances[local_i])
            prev = best.get(pi)
            if prev is None or d < prev.distance_m:
                best[pi] = ClearanceResult(
                    point_index=pi,
                    span_id=seg.span_id,
                    line_id=seg.line_id,
                    distance_m=d,
                    conductor_z_m=float(closest[local_i, 2]),
                    ground_elevation_m=seg.ground_elevation_m,
                    span_length_m=seg.span_length_m,
                )

    logger.info(
        "Evaluated %d vegetation points near conductor segments (of %d total vegetation points).",
        len(best),
        n,
    )
    return list(best.values())
