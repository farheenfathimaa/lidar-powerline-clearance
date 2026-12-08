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


@dataclass(slots=True)
class ClearanceArrays:
    """Vectorized clearance evaluation results for evaluated vegetation points."""

    point_index: np.ndarray
    span_id: np.ndarray
    line_id: np.ndarray
    distance_m: np.ndarray
    conductor_z_m: np.ndarray
    ground_elevation_m: np.ndarray
    span_length_m: np.ndarray

    @property
    def n_evaluated(self) -> int:
        return int(len(self.point_index))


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


def compute_clearances_arrays(
    *,
    veg_x: np.ndarray,
    veg_y: np.ndarray,
    veg_z: np.ndarray,
    segments: list[ConductorSegment3D],
    candidate_radius_m: float,
) -> ClearanceArrays:
    """Compute minimum clearance per vegetation point across nearby segments (vectorized)."""
    n = len(veg_x)
    if n == 0:
        logger.warning("No vegetation points to evaluate for clearance.")
        return ClearanceArrays(
            point_index=np.array([], dtype=np.int64),
            span_id=np.array([], dtype=np.int64),
            line_id=np.array([], dtype=object),
            distance_m=np.array([], dtype=float),
            conductor_z_m=np.array([], dtype=float),
            ground_elevation_m=np.array([], dtype=float),
            span_length_m=np.array([], dtype=float),
        )
    if not segments:
        raise ValueError("No conductor segments provided.")

    veg_xy = np.column_stack([veg_x, veg_y])
    tree = cKDTree(veg_xy)

    best_dist = np.full(n, np.inf, dtype=float)
    best_span = np.full(n, -1, dtype=np.int64)
    best_seg_idx = np.full(n, -1, dtype=np.int64)
    best_cond_z = np.empty(n, dtype=float)

    seg_line_ids = [seg.line_id for seg in segments]
    seg_ground = np.array([seg.ground_elevation_m for seg in segments], dtype=float)
    seg_span_len = np.array([seg.span_length_m for seg in segments], dtype=float)

    for seg_idx, seg in enumerate(segments):
        mid = (seg.p1 + seg.p2) / 2.0
        half_len = float(np.linalg.norm(seg.p2 - seg.p1) / 2.0)
        radius = float(candidate_radius_m + half_len)
        candidate_idxs = tree.query_ball_point(mid[:2], r=radius)
        if not candidate_idxs:
            continue

        idx = np.asarray(candidate_idxs, dtype=np.int64)
        pts = np.column_stack([veg_x[idx], veg_y[idx], veg_z[idx]])
        distances, _t, closest = point_to_segment_distance_3d(pts, seg.p1, seg.p2)

        better = (distances <= radius) & (distances < best_dist[idx])
        if np.any(better):
            b_idx = idx[better]
            best_dist[b_idx] = distances[better]
            best_span[b_idx] = seg.span_id
            best_seg_idx[b_idx] = seg_idx
            best_cond_z[b_idx] = closest[better, 2]

    evaluated_mask = best_seg_idx >= 0
    ev_idx = np.flatnonzero(evaluated_mask)
    ev_seg = best_seg_idx[ev_idx]

    logger.info(
        "Evaluated %d vegetation points near conductor segments (of %d total vegetation points).",
        len(ev_idx),
        n,
    )
    line_id_arr = np.array([seg_line_ids[i] for i in ev_seg], dtype=object)
    return ClearanceArrays(
        point_index=ev_idx,
        span_id=best_span[ev_idx],
        line_id=line_id_arr,
        distance_m=best_dist[ev_idx],
        conductor_z_m=best_cond_z[ev_idx],
        ground_elevation_m=seg_ground[ev_seg],
        span_length_m=seg_span_len[ev_seg],
    )


def compute_clearances(
    *,
    veg_x: np.ndarray,
    veg_y: np.ndarray,
    veg_z: np.ndarray,
    segments: list[ConductorSegment3D],
    candidate_radius_m: float,
) -> list[ClearanceResult]:
    """Compute minimum clearance per vegetation point across nearby segments."""
    arr = compute_clearances_arrays(
        veg_x=veg_x,
        veg_y=veg_y,
        veg_z=veg_z,
        segments=segments,
        candidate_radius_m=candidate_radius_m,
    )
    return [
        ClearanceResult(
            point_index=int(arr.point_index[i]),
            span_id=int(arr.span_id[i]),
            line_id=str(arr.line_id[i]),
            distance_m=float(arr.distance_m[i]),
            conductor_z_m=float(arr.conductor_z_m[i]),
            ground_elevation_m=float(arr.ground_elevation_m[i]),
            span_length_m=float(arr.span_length_m[i]),
        )
        for i in range(arr.n_evaluated)
    ]
