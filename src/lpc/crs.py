"""CRS helpers: UTM zone estimation and reprojection to a metric CRS."""

from __future__ import annotations

import logging

import geopandas as gpd
import numpy as np
from pyproj import CRS, Transformer

logger = logging.getLogger(__name__)


def estimate_utm_crs(lon: float, lat: float) -> CRS:
    """Estimate a UTM CRS for a WGS84 longitude/latitude point.

    Uses the standard UTM zone formula. This is a pragmatic choice for local
    distance measurements; it is not a survey-grade geodetic recommendation.
    """
    if not (-180.0 <= lon <= 180.0 and -90.0 <= lat <= 90.0):
        raise ValueError(f"Cannot estimate UTM zone from invalid lon/lat: {lon}, {lat}")
    zone = int((lon + 180) // 6) + 1
    zone = min(max(zone, 1), 60)
    epsg = (32600 + zone) if lat >= 0 else (32700 + zone)
    return CRS.from_epsg(epsg)


def crs_from_user_string(value: str | None) -> CRS | None:
    """Parse a user-provided CRS string, returning ``None`` if empty."""
    if value is None:
        return None
    value = str(value).strip()
    if not value:
        return None
    return CRS.from_user_input(value)


def ensure_projected_metric(crs: CRS | None, *, label: str) -> CRS:
    """Ensure a CRS is projected and uses metre units.

    Raises ``ValueError`` if the CRS is missing, geographic, or not metre-based.
    This enforces the "never measure distance in degrees" rule.
    """
    if crs is None:
        raise ValueError(f"{label} CRS is missing. A projected metric CRS is required.")
    if crs.is_geographic:
        raise ValueError(
            f"{label} CRS {crs.to_string()} is geographic (degrees). "
            "Reproject to a projected metric CRS before measuring distances."
        )
    # Check axis units. pyproj exposes axis_info; be defensive.
    units: list[str] = []
    for axis in crs.axis_info:
        unit = (axis.unit_name or "").lower()
        units.append(unit)
    if units and not any(u in {"metre", "meter", "m"} for u in units):
        raise ValueError(
            f"{label} CRS {crs.to_string()} does not use metre units (units={units}). "
            "Use a projected CRS in metres."
        )
    return crs


def choose_target_crs(
    *,
    target_crs: str | None,
    data_crs: CRS | None,
    sample_lon: float,
    sample_lat: float,
) -> CRS:
    """Choose the projected metric CRS to use for analysis.

    Priority: explicit config target -> projected data CRS -> UTM estimated from sample lon/lat.
    """
    explicit = crs_from_user_string(target_crs)
    if explicit is not None:
        return ensure_projected_metric(explicit, label="Target")

    if data_crs is not None and not data_crs.is_geographic:
        # Accept projected data CRS if metric.
        return ensure_projected_metric(data_crs, label="Data")

    utm = estimate_utm_crs(sample_lon, sample_lat)
    logger.info("Estimated UTM CRS from sample point: %s", utm.to_string())
    return utm


def reproject_points(
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    *,
    source_crs: CRS,
    target_crs: CRS,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Reproject XYZ point arrays from source to target CRS.

    Z is passed through unchanged (LAS elevations are already metres in common
    3DEP products; this tool does not perform vertical datum transforms).
    """
    if source_crs == target_crs:
        return x.astype(float), y.astype(float), z.astype(float)
    transformer = Transformer.from_crs(source_crs, target_crs, always_xy=True)
    x2, y2 = transformer.transform(x, y)
    return np.asarray(x2, dtype=float), np.asarray(y2, dtype=float), np.asarray(z, dtype=float)


def reproject_gdf(gdf: gpd.GeoDataFrame, target_crs: CRS) -> gpd.GeoDataFrame:
    """Reproject a GeoDataFrame to ``target_crs``, setting CRS if missing is not allowed."""
    if gdf.crs is None:
        raise ValueError("Cannot reproject GeoDataFrame with missing CRS.")
    if CRS.from_user_input(gdf.crs) == target_crs:
        return gdf
    return gdf.to_crs(target_crs)


def to_wgs84(gdf: gpd.GeoDataFrame) -> gpd.GeoDataFrame:
    """Reproject a GeoDataFrame to WGS84 for web mapping."""
    if gdf.crs is None:
        raise ValueError("Cannot convert GeoDataFrame with missing CRS to WGS84.")
    return gdf.to_crs(4326)


def bounds_center_lonlat(
    gdf: gpd.GeoDataFrame,
    *,
    source_crs: CRS | None = None,
) -> tuple[float, float]:
    """Return (lon, lat) center of bounds for UTM estimation.

    If data is already geographic, uses it directly. Otherwise transforms bounds
    center to WGS84.
    """
    if gdf.empty:
        raise ValueError("Cannot compute bounds center of empty GeoDataFrame.")
    crs = CRS.from_user_input(gdf.crs) if gdf.crs is not None else source_crs
    if crs is None:
        raise ValueError("Cannot compute lon/lat center without a CRS.")
    minx, miny, maxx, maxy = gdf.total_bounds
    cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
    if crs.is_geographic:
        return float(cx), float(cy)
    transformer = Transformer.from_crs(crs, CRS.from_epsg(4326), always_xy=True)
    lon, lat = transformer.transform(cx, cy)
    return float(lon), float(lat)


def point_cloud_center_lonlat(
    x: np.ndarray,
    y: np.ndarray,
    *,
    source_crs: CRS,
) -> tuple[float, float]:
    """Return center (lon, lat) of a point cloud for UTM estimation."""
    if len(x) == 0:
        raise ValueError("Cannot compute center of empty point cloud.")
    cx = float((np.min(x) + np.max(x)) / 2.0)
    cy = float((np.min(y) + np.max(y)) / 2.0)
    if source_crs.is_geographic:
        return cx, cy
    transformer = Transformer.from_crs(source_crs, CRS.from_epsg(4326), always_xy=True)
    lon, lat = transformer.transform(cx, cy)
    return float(lon), float(lat)
