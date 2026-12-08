"""Vegetation point selection and simple ground-height estimation."""

from __future__ import annotations

import logging
from dataclasses import dataclass

import numpy as np

logger = logging.getLogger(__name__)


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
    """Estimate ground elevation per point using a simple grid-minimum method.

    For each grid cell, the minimum Z among ground-class points (or all points
    when no ground class is provided) is used as the ground elevation. Points in
    empty cells fall back to the nearest populated cell's ground value.

    This is a lightweight approximation suitable for small demo tiles; it is not
    a substitute for a proper DEM/ground classification algorithm.
    """
    if len(x) == 0:
        return np.array([], dtype=float)
    if cell_size_m <= 0:
        raise ValueError("cell_size_m must be > 0.")

    # Determine which points to use as ground samples
    if ground_class_mask is not None and np.any(ground_class_mask):
        gx, gy, gz = x[ground_class_mask], y[ground_class_mask], z[ground_class_mask]
        source = "ground-class points"
    else:
        gx, gy, gz = x, y, z
        source = "all points (no ground class available)"

    logger.info("Estimating ground elevation from %d %s, cell_size=%.1fm", len(gx), source, cell_size_m)

    min_x, min_y = float(np.min(x)), float(np.min(y))
    ix = np.floor((gx - min_x) / cell_size_m).astype(int)
    iy = np.floor((gy - min_y) / cell_size_m).astype(int)
    ix_all = np.floor((x - min_x) / cell_size_m).astype(int)
    iy_all = np.floor((y - min_y) / cell_size_m).astype(int)

    # Build dict of cell -> min z
    cell_ground: dict[tuple[int, int], float] = {}
    for cx_i, cy_i, cz in zip(ix, iy, gz, strict=False):
        key = (int(cx_i), int(cy_i))
        prev = cell_ground.get(key)
        if prev is None or cz < prev:
            cell_ground[key] = float(cz)

    # If no cells, fallback to global min
    if not cell_ground:
        return np.full(len(x), float(np.min(z)), dtype=float)

    # For fast nearest-cell fallback, store arrays of populated cells
    pop_keys = np.array(list(cell_ground.keys()), dtype=int)
    pop_vals = np.array(list(cell_ground.values()), dtype=float)

    # Assign ground per point
    ground = np.empty(len(x), dtype=float)
    # Vectorized lookup for common case: direct hit
    # Use a simple loop over unique cells in the query to keep it light and readable.
    query_keys = list(zip(ix_all.tolist(), iy_all.tolist(), strict=False))
    # Cache lookups
    cache: dict[tuple[int, int], float] = {}
    for i, key in enumerate(query_keys):
        val = cache.get(key)
        if val is None:
            val = cell_ground.get(key)
            if val is None:
                # nearest populated cell (Manhattan in cell index space)
                d = np.abs(pop_keys[:, 0] - key[0]) + np.abs(pop_keys[:, 1] - key[1])
                val = float(pop_vals[int(np.argmin(d))])
            cache[key] = val
        ground[i] = val
    return ground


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
) -> VegetationSelection:
    """Select vegetation points by class code, with height-above-ground fallback.

    Fallback is used when classification is missing, all zero (common unclassified
    sentinel), or contains none of the requested vegetation codes.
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
        mask = np.isin(classification.astype(int), np.array(sorted(codes), dtype=int))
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
        # If there are ground points (class 2), use them for the ground estimate.
        ground_class_mask = classification.astype(int) == 2
        if not np.any(ground_class_mask):
            ground_class_mask = None

    ground = estimate_ground_elevation(x, y, z, cell_size_m=ground_cell_size_m, ground_class_mask=ground_class_mask)
    hag = z - ground
    mask = (hag >= float(height_min_m)) & (hag <= float(height_max_m))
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
        reason=f"fallback: {reason}; used HAG in [{height_min_m}, {height_max_m}] m",
        height_above_ground=hag,
    )
