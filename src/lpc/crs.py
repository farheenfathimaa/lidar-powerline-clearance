"""CRS helpers: UTM zone estimation, compound CRS / unit handling, and reprojection."""

from __future__ import annotations

import logging
import re

import geopandas as gpd
import numpy as np
from pyproj import CRS, Transformer

logger = logging.getLogger(__name__)

METRE_UNIT_NAMES = {"metre", "meter", "m"}
US_SURVEY_FOOT_TO_M = 1200.0 / 3937.0
INTL_FOOT_TO_M = 0.3048

_VERTICAL_UNIT_ALIASES: dict[str, str] = {
    "auto": "auto",
    "m": "meters",
    "meter": "meters",
    "meters": "meters",
    "metre": "meters",
    "metres": "meters",
    "ft": "feet",
    "foot": "feet",
    "feet": "feet",
    "international_foot": "feet",
    "international_feet": "feet",
    "us_ft": "us_survey_feet",
    "us-ft": "us_survey_feet",
    "usft": "us_survey_feet",
    "us_survey_foot": "us_survey_feet",
    "us_survey_feet": "us_survey_feet",
    "us survey foot": "us_survey_feet",
    "us survey feet": "us_survey_feet",
    "foot_us": "us_survey_feet",
}


def normalize_vertical_units(value: str | None) -> str:
    """Normalize a vertical units setting to ``auto``, ``meters``, ``feet``, or ``us_survey_feet``."""
    if value is None:
        return "auto"
    key = str(value).strip().lower()
    if key in _VERTICAL_UNIT_ALIASES:
        return _VERTICAL_UNIT_ALIASES[key]
    raise ValueError(
        f"Unsupported vertical_units={value!r}. Expected one of: auto, meters, feet, us_survey_feet."
    )


def vertical_unit_factor(unit: str) -> float:
    """Return the multiplicative factor to convert ``unit`` to meters."""
    norm = normalize_vertical_units(unit)
    if norm == "meters":
        return 1.0
    if norm == "feet":
        return INTL_FOOT_TO_M
    if norm == "us_survey_feet":
        return US_SURVEY_FOOT_TO_M
    raise ValueError(f"Cannot get conversion factor for vertical_units={unit!r}.")


def extract_horizontal_crs(crs: CRS) -> CRS:
    """Return the horizontal component of a CRS (unwrapping Compound CRS if needed)."""
    if crs.is_compound and crs.sub_crs_list:
        for sub in crs.sub_crs_list:
            if not sub.is_vertical:
                return sub
        return crs.sub_crs_list[0]
    if crs.is_vertical:
        raise ValueError(f"CRS {crs.to_string()} is vertical-only and lacks a horizontal component.")
    return crs


def format_crs_short(crs: CRS) -> str:
    """Return a concise readable CRS string (avoiding multi-hundred-char WKT dumps)."""
    epsg = crs.to_epsg()
    if epsg is not None:
        return f"EPSG:{epsg} ({crs.name})"
    name = (crs.name or "").strip()
    if name and name.lower() != "unnamed":
        return name
    return crs.to_string()


def _unit_from_name_and_factor(unit_name: str, factor: float | None) -> tuple[str, float] | None:
    name_l = (unit_name or "").strip().lower()
    if factor is not None:
        if abs(factor - US_SURVEY_FOOT_TO_M) < 1e-7:
            return ("us_survey_feet", US_SURVEY_FOOT_TO_M)
        if abs(factor - INTL_FOOT_TO_M) < 1e-7:
            return ("feet", INTL_FOOT_TO_M)
        if abs(factor - 1.0) < 1e-7:
            return ("meters", 1.0)
    if "survey" in name_l or "foot_us" in name_l or "us-ft" in name_l:
        return ("us_survey_feet", US_SURVEY_FOOT_TO_M)
    if "foot" in name_l or "feet" in name_l or name_l == "ft":
        return ("feet", INTL_FOOT_TO_M)
    if name_l in METRE_UNIT_NAMES:
        return ("meters", 1.0)
    return None


def detect_vertical_units(
    crs: CRS | None,
    *,
    raw_wkt: str | None = None,
    geokey_vertical_unit: int | None = None,
) -> tuple[str, float, str]:
    """Detect vertical Z units from a CRS, WKT string, or LAS VerticalUnitsGeoKey.

    Returns ``(canonical_unit, factor_to_meters, source_description)``.
    """
    if crs is not None:
        vert_crs: CRS | None = None
        if crs.is_compound and crs.sub_crs_list:
            for sub in crs.sub_crs_list:
                if sub.is_vertical:
                    vert_crs = sub
                    break
        elif crs.is_vertical:
            vert_crs = crs

        if vert_crs is not None and vert_crs.axis_info:
            axis = vert_crs.axis_info[0]
            parsed = _unit_from_name_and_factor(axis.unit_name or "", axis.unit_conversion_factor)
            if parsed is not None:
                unit, factor = parsed
                return (
                    unit,
                    factor,
                    f"vertical CRS {format_crs_short(vert_crs)} ({axis.unit_name})",
                )

    if geokey_vertical_unit is not None:
        if geokey_vertical_unit == 9001:
            return ("meters", 1.0, "GeoTIFF VerticalUnitsGeoKey=9001 (metre)")
        if geokey_vertical_unit == 9002:
            return ("feet", INTL_FOOT_TO_M, "GeoTIFF VerticalUnitsGeoKey=9002 (foot)")
        if geokey_vertical_unit == 9003:
            return (
                "us_survey_feet",
                US_SURVEY_FOOT_TO_M,
                "GeoTIFF VerticalUnitsGeoKey=9003 (US survey foot)",
            )

    if raw_wkt:
        # Fallback regex inspection on VERT_CS / VERTCRS block if pyproj could not extract vertical sub-CRS
        m = re.search(r'(?:VERT_CS|VERTCRS)\[.*?UNIT\["([^"]+)",\s*([0-9.eE+-]+)', raw_wkt, re.S)
        if m:
            wkt_unit_name = m.group(1)
            try:
                wkt_factor = float(m.group(2))
            except ValueError:
                wkt_factor = None
            parsed = _unit_from_name_and_factor(wkt_unit_name, wkt_factor)
            if parsed is not None:
                unit, factor = parsed
                return (unit, factor, f"WKT vertical unit {wkt_unit_name!r}")

    return ("meters", 1.0, "assumed meters (no vertical CRS unit metadata)")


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


def _horizontal_units_are_metres(crs: CRS) -> tuple[bool, list[str]]:
    horiz = extract_horizontal_crs(crs)
    units = [(axis.unit_name or "").strip().lower() for axis in horiz.axis_info]
    ok = bool(units) and all(u in METRE_UNIT_NAMES for u in units)
    return ok, units


def ensure_projected_metric(crs: CRS | None, *, label: str) -> CRS:
    """Ensure a CRS has a projected horizontal component using metre units.

    Unwraps compound CRSs to their horizontal component and raises ``ValueError``
    if the CRS is missing, geographic, or not metre-based.
    """
    if crs is None:
        raise ValueError(f"{label} CRS is missing. A projected metric CRS is required.")
    horiz = extract_horizontal_crs(crs)
    if horiz.is_geographic:
        raise ValueError(
            f"{label} CRS {horiz.to_string()} is geographic (degrees). "
            "Reproject to a projected metric CRS before measuring distances."
        )
    ok, units = _horizontal_units_are_metres(horiz)
    if not ok:
        raise ValueError(
            f"{label} CRS {horiz.to_string()} does not use metre units (units={units}). "
            "Use a projected CRS in metres."
        )
    return horiz


def choose_target_crs(
    *,
    target_crs: str | None,
    data_crs: CRS | None,
    sample_lon: float,
    sample_lat: float,
) -> CRS:
    """Choose the projected metric CRS to use for analysis.

    Priority: explicit config target -> metric projected horizontal data CRS -> UTM estimated from sample lon/lat.
    """
    explicit = crs_from_user_string(target_crs)
    if explicit is not None:
        return ensure_projected_metric(explicit, label="Target")

    if data_crs is not None:
        horiz = extract_horizontal_crs(data_crs)
        if not horiz.is_geographic:
            ok, units = _horizontal_units_are_metres(horiz)
            if ok:
                return horiz
            logger.info(
                "Source CRS %s uses non-metre horizontal units (%s); estimating local UTM CRS instead.",
                format_crs_short(horiz),
                units,
            )

    utm = estimate_utm_crs(sample_lon, sample_lat)
    logger.info("Estimated UTM CRS from sample point: %s", format_crs_short(utm))
    return utm


def reproject_points(
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    *,
    source_crs: CRS,
    target_crs: CRS,
) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Reproject XYZ point arrays from source horizontal CRS to target horizontal CRS.

    Z is passed through unchanged (vertical unit conversion is handled on load).
    """
    horiz_src = extract_horizontal_crs(source_crs)
    horiz_tgt = extract_horizontal_crs(target_crs)
    if horiz_src == horiz_tgt:
        return np.asarray(x, dtype=float), np.asarray(y, dtype=float), np.asarray(z, dtype=float)
    transformer = Transformer.from_crs(horiz_src, horiz_tgt, always_xy=True)
    x2, y2 = transformer.transform(x, y)
    return np.asarray(x2, dtype=float), np.asarray(y2, dtype=float), np.asarray(z, dtype=float)


def reproject_gdf(gdf: gpd.GeoDataFrame, target_crs: CRS) -> gpd.GeoDataFrame:
    """Reproject a GeoDataFrame to ``target_crs``, setting CRS if missing is not allowed."""
    if gdf.crs is None:
        raise ValueError("Cannot reproject GeoDataFrame with missing CRS.")
    horiz_tgt = extract_horizontal_crs(target_crs)
    if CRS.from_user_input(gdf.crs) == horiz_tgt:
        return gdf
    return gdf.to_crs(horiz_tgt)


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
    horiz = extract_horizontal_crs(crs)
    minx, miny, maxx, maxy = gdf.total_bounds
    cx, cy = (minx + maxx) / 2.0, (miny + maxy) / 2.0
    if horiz.is_geographic:
        return float(cx), float(cy)
    transformer = Transformer.from_crs(horiz, CRS.from_epsg(4326), always_xy=True)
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
    horiz = extract_horizontal_crs(source_crs)
    cx = float((np.min(x) + np.max(x)) / 2.0)
    cy = float((np.min(y) + np.max(y)) / 2.0)
    if horiz.is_geographic:
        return cx, cy
    transformer = Transformer.from_crs(horiz, CRS.from_epsg(4326), always_xy=True)
    lon, lat = transformer.transform(cx, cy)
    return float(lon), float(lat)
