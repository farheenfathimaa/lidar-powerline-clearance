"""Input validation and geometry repair helpers."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import geopandas as gpd
import numpy as np
from pyproj import CRS
from shapely import make_valid
from shapely.geometry.base import BaseGeometry

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PointCloudStats:
    """Basic quality/size stats for a point cloud."""

    point_count: int
    min_x: float
    max_x: float
    min_y: float
    max_y: float
    min_z: float
    max_z: float
    area_m2: float
    density_pts_per_m2: float
    crs: str | None


def require_file(path: Path, *, label: str) -> Path:
    """Ensure an input file exists and is a file."""
    if not path.exists():
        raise FileNotFoundError(f"{label} not found: {path}")
    if not path.is_file():
        raise FileNotFoundError(f"{label} is not a file: {path}")
    return path


def validate_point_cloud_arrays(
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    *,
    source_crs: CRS | None,
) -> PointCloudStats:
    """Validate raw point arrays and return basic stats.

    Checks for emptiness, non-finite coordinates, missing CRS, and suspicious
    lat/lon swap when the CRS is geographic.
    """
    if len(x) == 0 or len(y) == 0 or len(z) == 0:
        raise ValueError("Point cloud contains no points.")
    if not (len(x) == len(y) == len(z)):
        raise ValueError("Point arrays must have the same length.")

    finite = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    finite_count = int(np.count_nonzero(finite))
    if finite_count == 0:
        raise ValueError("Point cloud contains no finite coordinates.")
    if finite_count != len(x):
        logger.warning(
            "Point cloud has %d non-finite points (of %d); they will be ignored.",
            len(x) - finite_count,
            len(x),
        )

    xf, yf, zf = x[finite], y[finite], z[finite]
    min_x, max_x = float(np.min(xf)), float(np.max(xf))
    min_y, max_y = float(np.min(yf)), float(np.max(yf))
    min_z, max_z = float(np.min(zf)), float(np.max(zf))

    if source_crs is None:
        raise ValueError(
            "Point cloud CRS is missing. Provide source_point_cloud_crs in config or use a LAS/LAZ with embedded CRS."
        )

    check_coordinate_sanity(min_x, max_x, min_y, max_y, source_crs, label="Point cloud")

    # Area/density: meaningful only in projected coordinates. For geographic CRS we
    # report area as NaN and compute density after reprojection in the pipeline.
    area_m2 = float((max_x - min_x) * (max_y - min_y))
    density = float(finite_count / area_m2) if area_m2 > 0 else 0.0
    stats = PointCloudStats(
        point_count=finite_count,
        min_x=min_x,
        max_x=max_x,
        min_y=min_y,
        max_y=max_y,
        min_z=min_z,
        max_z=max_z,
        area_m2=area_m2,
        density_pts_per_m2=density,
        crs=source_crs.to_string(),
    )
    logger.info(
        "Point cloud: %d points, z=[%.2f, %.2f], bounds=(%.3f, %.3f, %.3f, %.3f), crs=%s",
        stats.point_count,
        stats.min_z,
        stats.max_z,
        min_x,
        min_y,
        max_x,
        max_y,
        source_crs.to_string(),
    )
    if not source_crs.is_geographic:
        logger.info("Point cloud density (approx): %.4f pts/m^2 over %.1f m^2", density, area_m2)
    else:
        logger.info("Point cloud density will be reported after reprojection to metric CRS.")
    return stats


def check_coordinate_sanity(
    min_x: float,
    max_x: float,
    min_y: float,
    max_y: float,
    crs: CRS,
    *,
    label: str,
) -> None:
    """Check for obviously bad bounds and common lat/lon swaps."""
    for name, val in [("min_x", min_x), ("max_x", max_x), ("min_y", min_y), ("max_y", max_y)]:
        if not np.isfinite(val):
            raise ValueError(f"{label} has non-finite bound {name}={val}.")

    if crs.is_geographic:
        # x=lon, y=lat in EPSG:4326 axis order used by pyproj/GIS tools.
        if min_x < -180 or max_x > 180 or min_y < -90 or max_y > 90:
            # Common swap: lat in x, lon in y
            if min_y >= -180 and max_y <= 180 and min_x >= -90 and max_x <= 90:
                raise ValueError(
                    f"{label} coordinates look swapped (lat/lon order). "
                    f"Bounds x=[{min_x}, {max_x}] y=[{min_y}, {max_y}] are invalid for lon/lat "
                    "but plausible if swapped. Use lon,lat (x,y) order."
                )
            raise ValueError(
                f"{label} has coordinates outside WGS84 bounds: "
                f"x=[{min_x}, {max_x}] y=[{min_y}, {max_y}] for geographic CRS {crs.to_string()}."
            )
        # Heuristic: if x looks like latitude range and y like longitude range, warn.
        looks_like_lat_lon_swap = (
            abs(min_x) <= 90 and abs(max_x) <= 90 and abs(min_y) > 90 and abs(max_y) <= 180
        )
        if looks_like_lat_lon_swap:
            raise ValueError(
                f"{label} coordinates may be swapped (lat/lon). "
                f"Got x=[{min_x}, {max_x}] (looks like latitude) and y=[{min_y}, {max_y}] "
                "(looks like longitude). Expected x=lon, y=lat."
            )
    else:
        # Projected: bounds should be reasonably large (metres/feet) but not degrees-like tiny.
        # Also catch absurd values.
        if abs(max_x) > 1e8 or abs(max_y) > 1e8:
            raise ValueError(
                f"{label} has implausible projected bounds: x=[{min_x}, {max_x}] y=[{min_y}, {max_y}]."
            )
        # A common mistake: geographic coords stored with a projected CRS.
        if (-180 <= min_x <= 180 and -180 <= max_x <= 180 and -90 <= min_y <= 90 and -90 <= max_y <= 90):
            logger.warning(
                "%s CRS is projected (%s) but coordinates look like degrees. "
                "Verify the source CRS is correct.",
                label,
                crs.to_string(),
            )


def validate_and_repair_powerlines(
    gdf: gpd.GeoDataFrame,
    *,
    source_crs: CRS | None = None,
) -> gpd.GeoDataFrame:
    """Validate a power-line GeoDataFrame and repair invalid geometries.

    - Drops empty/missing geometries.
    - Repairs invalid geometries with ``shapely.make_valid`` and logs.
    - Explodes multi-geometries/collections to line parts.
    - Ensures CRS is present.
    - Checks bounds sanity / lat-lon swap.
    """
    if gdf.empty:
        raise ValueError("Power-line layer contains no features.")

    if source_crs is not None:
        if gdf.crs is not None:
            existing = CRS.from_user_input(gdf.crs)
            if existing != source_crs:
                logger.warning(
                    "Power-line layer CRS (%s) differs from configured source_power_lines_crs (%s); using configured CRS.",
                    existing.to_string(),
                    source_crs.to_string(),
                )
        gdf = gdf.set_crs(source_crs, allow_override=True)
        logger.info("Using configured power-line CRS: %s", source_crs.to_string())
    elif gdf.crs is None:
        raise ValueError("Power-line layer has no CRS. Set source_power_lines_crs in config.")
    else:
        gdf = gdf.copy()

    crs = CRS.from_user_input(gdf.crs)

    # Drop missing/empty
    before = len(gdf)
    gdf = gdf[~gdf.geometry.is_empty & gdf.geometry.notna()].copy()
    dropped = before - len(gdf)
    if dropped:
        logger.warning("Dropped %d empty/missing power-line geometries.", dropped)
    if gdf.empty:
        raise ValueError("Power-line layer has no non-empty geometries.")

    # Repair invalid geometries
    invalid_mask = ~gdf.geometry.is_valid
    invalid_count = int(invalid_mask.sum())
    if invalid_count:
        logger.warning("Repairing %d invalid power-line geometries with make_valid().", invalid_count)
        gdf.loc[invalid_mask, "geometry"] = gdf.loc[invalid_mask, "geometry"].apply(_safe_make_valid)
        # Drop any that became empty after repair
        gdf = gdf[~gdf.geometry.is_empty & gdf.geometry.notna()].copy()

    # Keep only linework (LineString/MultiLineString). Explode collections.
    gdf = gdf.explode(index_parts=False, ignore_index=True)
    gdf = gdf[gdf.geometry.type.isin(["LineString", "MultiLineString"])].copy()
    if gdf.empty:
        raise ValueError("Power-line layer has no line geometries after validation.")
    # Explode MultiLineString to LineString for simpler downstream handling
    gdf = gdf.explode(index_parts=False, ignore_index=True)
    gdf = gdf[gdf.geometry.type == "LineString"].copy()
    if gdf.empty:
        raise ValueError("Power-line layer has no LineString geometries after validation.")

    minx, miny, maxx, maxy = gdf.total_bounds
    check_coordinate_sanity(float(minx), float(maxx), float(miny), float(maxy), crs, label="Power-line layer")

    logger.info(
        "Power-line layer: %d line features, bounds=(%.6f, %.6f, %.6f, %.6f), crs=%s",
        len(gdf),
        minx,
        miny,
        maxx,
        maxy,
        crs.to_string(),
    )
    return gdf.reset_index(drop=True)


def _safe_make_valid(geom: BaseGeometry) -> BaseGeometry:
    """Repair a geometry, returning an empty geometry on failure (to be dropped)."""
    try:
        fixed = make_valid(geom)
        if fixed is None:
            return geom.convex_hull  # fallback; will likely be dropped later if not line
        return fixed
    except Exception as exc:  # pragma: no cover - defensive
        logger.warning("make_valid failed (%s); dropping geometry.", exc)
        from shapely import wkt

        return wkt.loads("GEOMETRYCOLLECTION EMPTY")
