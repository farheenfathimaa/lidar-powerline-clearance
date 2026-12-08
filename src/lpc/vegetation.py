"""Vegetation point selection and vectorized ground-height estimation."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np
from scipy.spatial import cKDTree

logger = logging.getLogger(__name__)

DEFAULT_HAG_EXCLUDE_CLASS_CODES: tuple[int, ...] = (2, 6, 7, 9, 10, 11, 13, 14, 15, 16, 17, 18)


@dataclass(slots=True)
class VegetationSelection:
    """Result of vegetation selection."""

    mask: np.ndarray
    method: str  # "classification" or "height_above_ground"
    reason: str
    height_above_ground: np.ndarray | None


def estimate_ground_elevation(
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    *,
    cell_size_m: float,
    ground_class_mask: np.ndarray | None = None,
) -> np.ndarray:
    """Estimate ground elevation per point using a vectorized grid-minimum method.

    For each grid cell, the minimum Z among ground-class points (or all points
    when no ground class is provided) is used as the ground elevation. Points in
    empty cells fall back to the nearest populated cell's ground value via
    ``cKDTree``.

    This is a lightweight approximation suitable for screening; it is not a
    substitute for a proper DEM/ground classification algorithm.
    """
    if len(x) == 0:
        return np.array([], dtype=float)
    if cell_size_m <= 0:
        raise ValueError("cell_size_m must be > 0.")

    if ground_class_mask is not None and np.any(ground_class_mask):
        gx, gy, gz = x[ground_class_mask], y[ground_class_mask], z[ground_class_mask]
        source = "ground-class points"
    else:
        gx, gy, gz = x, y, z
        source = "all points (no ground class available)"

    logger.info("Estimating ground elevation from %d %s, cell_size=%.1fm", len(gx), source, cell_size_m)

    min_x = float(np.min(x))
    min_y = float(np.min(y))
    ix_g = np.floor((gx - min_x) / cell_size_m).astype(np.int64)
    iy_g = np.floor((gy - min_y) / cell_size_m).astype(np.int64)
    ix_all = np.floor((x - min_x) / cell_size_m).astype(np.int64)
    iy_all = np.floor((y - min_y) / cell_size_m).astype(np.int64)

    min_cx = int(min(np.min(ix_g), np.min(ix_all)))
    min_cy = int(min(np.min(iy_g), np.min(iy_all)))
    ix_g -= min_cx
    iy_g -= min_cy
    ix_all -= min_cx
    iy_all -= min_cy

    nx = int(max(np.max(ix_g), np.max(ix_all))) + 1
    ny = int(max(np.max(iy_g), np.max(iy_all))) + 1

    if nx * ny <= 5_000_000:
        # Fast dense grid path via np.minimum.at
        grid_min = np.full(nx * ny, np.inf, dtype=float)
        flat_g = iy_g * nx + ix_g
        np.minimum.at(grid_min, flat_g, gz)

        pop_flat = np.flatnonzero(np.isfinite(grid_min))
        if len(pop_flat) == 0:
            return np.full(len(x), float(np.min(z)), dtype=float)

        pop_vals = grid_min[pop_flat]
        flat_all = iy_all * nx + ix_all
        ground = grid_min[flat_all]

        missing = ~np.isfinite(ground)
        if np.any(missing):
            pop_y, pop_x = np.divmod(pop_flat, nx)
            tree = cKDTree(np.column_stack([pop_x, pop_y]))
            miss_flat = flat_all[missing]
            uniq_miss, inv = np.unique(miss_flat, return_inverse=True)
            my, mx = np.divmod(uniq_miss, nx)
            _, nearest_idx = tree.query(np.column_stack([mx, my]), k=1)
            ground[missing] = pop_vals[nearest_idx[inv]]
        return ground

    # Sparse fallback for huge grids / tiny cell sizes
    g_cells = np.column_stack([ix_g, iy_g])
    order = np.lexsort((iy_g, ix_g))
    g_sorted = g_cells[order]
    gz_sorted = gz[order]
    diff = np.any(np.diff(g_sorted, axis=0) != 0, axis=1)
    starts = np.concatenate(([0], np.flatnonzero(diff) + 1))
    pop_cells = g_sorted[starts]
    pop_vals = np.minimum.reduceat(gz_sorted, starts)

    tree = cKDTree(pop_cells)
    all_cells = np.column_stack([ix_all, iy_all])
    uniq_cells, inv = np.unique(all_cells, axis=0, return_inverse=True)
    _, nearest_idx = tree.query(uniq_cells, k=1)
    return pop_vals[nearest_idx[inv]]


def select_vegetation_points(
    *,
    classification: np.ndarray | None,
    vegetation_class_codes: list[int],
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    ground_cell_size_m: float = 25.0,
    height_min_m: float = 2.0,
    height_max_m: float = 60.0,
    exclude_class_codes: list[int] | None = None,
) -> VegetationSelection:
    """Select vegetation points by class code, with height-above-ground fallback.

    Fallback is used when classification is missing, all zero (common unclassified
    sentinel), or contains none of the requested vegetation codes. In fallback
    mode, known non-vegetation ASPRS classes (ground, building, noise, water,
    bridge deck, wire, tower) are excluded when classification is available.
    """
    codes = set(int(c) for c in vegetation_class_codes)
    use_classification = False
    reason = ""

    if classification is None:
        reason = "classification dimension is missing"
    else:
        unique = set(int(v) for v in np.unique(classification))
        if unique.issubset({0}):
            reason = "classification is unclassified (all zeros)"
        elif not (unique & codes):
            reason = f"no vegetation class codes {sorted(codes)} found in data (present: {sorted(unique)[:10]})"
        else:
            use_classification = True

    if use_classification:
        assert classification is not None
        mask = np.isin(classification, np.array(sorted(codes), dtype=classification.dtype))
        count = int(np.count_nonzero(mask))
        logger.info(
            "Selected %d vegetation points by classification codes %s (of %d total).",
            count,
            sorted(codes),
            len(mask),
        )
        if count == 0:
            logger.warning("Vegetation class filter matched zero points.")
        return VegetationSelection(
            mask=mask,
            method="classification",
            reason=f"matched ASPRS/LAS class codes {sorted(codes)}",
            height_above_ground=None,
        )

    # Fallback: height above ground
    logger.warning(
        "Falling back to height-above-ground vegetation selection because %s. "
        "This is less reliable than classified data.",
        reason,
    )
    ground_class_mask = None
    if classification is not None:
        ground_class_mask = classification == 2
        if not np.any(ground_class_mask):
            ground_class_mask = None

    ground = estimate_ground_elevation(
        x, y, z, cell_size_m=ground_cell_size_m, ground_class_mask=ground_class_mask
    )
    hag = z - ground
    mask = (hag >= float(height_min_m)) & (hag <= float(height_max_m))

    excl_list = (
        list(DEFAULT_HAG_EXCLUDE_CLASS_CODES)
        if exclude_class_codes is None
        else [int(c) for c in exclude_class_codes]
    )
    excluded_note = ""
    if classification is not None and excl_list:
        excl_arr = np.array(sorted(set(excl_list)), dtype=int)
        non_veg = np.isin(classification.astype(int), excl_arr)
        excluded_hits = int(np.count_nonzero(mask & non_veg))
        if excluded_hits > 0:
            mask &= ~non_veg
            excluded_note = f"; excluded {excluded_hits} non-vegetation classified points (classes {sorted(set(excl_list))})"
            logger.info(
                "HAG fallback excluded %d points belonging to non-vegetation classes %s.",
                excluded_hits,
                sorted(set(excl_list)),
            )

    count = int(np.count_nonzero(mask))
    logger.info(
        "Selected %d vegetation-like points by height above ground [%.1f, %.1f] m (of %d total).",
        count,
        height_min_m,
        height_max_m,
        len(mask),
    )
    return VegetationSelection(
        mask=mask,
        method="height_above_ground",
        reason=f"fallback: {reason}; used HAG in [{height_min_m}, {height_max_m}] m{excluded_note}",
        height_above_ground=hag,
    )
