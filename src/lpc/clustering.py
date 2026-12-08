"""Cluster flagged points per span and rank spans by minimum clearance."""

from __future__ import annotations

import logging
from dataclasses import asdict, dataclass

import numpy as np
import pandas as pd
from scipy.spatial import cKDTree

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class SpanSummary:
    """Aggregated clearance summary for a span."""

    span_id: int
    line_id: str
    min_clearance_m: float
    mean_clearance_m: float
    flagged_point_count: int
    cluster_count: int
    worst_point_x: float
    worst_point_y: float
    worst_point_z: float
    ground_elevation_m: float
    span_length_m: float


def cluster_points_xy(
    x: np.ndarray,
    y: np.ndarray,
    *,
    distance_m: float,
) -> np.ndarray:
    """Cluster points by 2D proximity using connected components.

    Two points are in the same cluster if they are within ``distance_m`` of each
    other (transitively). Returns an integer label array of shape ``(N,)``.
    """
    n = len(x)
    if n == 0:
        return np.array([], dtype=int)
    if n == 1:
        return np.array([0], dtype=int)

    coords = np.column_stack([x, y])
    tree = cKDTree(coords)
    pairs = tree.query_pairs(r=float(distance_m))

    parent = list(range(n))

    def find(i: int) -> int:
        while parent[i] != i:
            parent[i] = parent[parent[i]]
            i = parent[i]
        return i

    def union(i: int, j: int) -> None:
        ri, rj = find(i), find(j)
        if ri != rj:
            parent[rj] = ri

    for i, j in pairs:
        union(i, j)

    roots = [find(i) for i in range(n)]
    # Relabel to 0..k-1 in order of appearance
    remap: dict[int, int] = {}
    labels = np.empty(n, dtype=int)
    for i, r in enumerate(roots):
        if r not in remap:
            remap[r] = len(remap)
        labels[i] = remap[r]
    return labels


def build_span_summaries(
    flagged_df: pd.DataFrame,
    *,
    cluster_distance_m: float,
) -> pd.DataFrame:
    """Group flagged points by span, cluster them, and rank spans by min clearance.

    Expects a DataFrame with at least columns:
    ``span_id, line_id, distance_m, x, y, z, ground_elevation_m, span_length_m``.
    """
    if flagged_df.empty:
        return pd.DataFrame(
            columns=[
                "rank",
                "span_id",
                "line_id",
                "min_clearance_m",
                "mean_clearance_m",
                "flagged_point_count",
                "cluster_count",
                "worst_point_x",
                "worst_point_y",
                "worst_point_z",
                "ground_elevation_m",
                "span_length_m",
            ]
        )

    summaries: list[SpanSummary] = []
    for (span_id, line_id), group in flagged_df.groupby(["span_id", "line_id"], dropna=False):
        labels = cluster_points_xy(
            group["x"].to_numpy(dtype=float),
            group["y"].to_numpy(dtype=float),
            distance_m=cluster_distance_m,
        )
        cluster_count = int(len(np.unique(labels))) if len(labels) else 0
        worst_idx = group["distance_m"].astype(float).idxmin()
        worst = group.loc[worst_idx]
        summaries.append(
            SpanSummary(
                span_id=int(span_id),
                line_id=str(line_id),
                min_clearance_m=float(group["distance_m"].min()),
                mean_clearance_m=float(group["distance_m"].mean()),
                flagged_point_count=int(len(group)),
                cluster_count=cluster_count,
                worst_point_x=float(worst["x"]),
                worst_point_y=float(worst["y"]),
                worst_point_z=float(worst["z"]),
                ground_elevation_m=float(worst.get("ground_elevation_m", np.nan)),
                span_length_m=float(worst.get("span_length_m", np.nan)),
            )
        )

    out = pd.DataFrame([asdict(s) for s in summaries])
    out = out.sort_values(["min_clearance_m", "flagged_point_count"], ascending=[True, False]).reset_index(drop=True)
    out.insert(0, "rank", np.arange(1, len(out) + 1))
    logger.info("Built span summaries for %d flagged spans.", len(out))
    return out
