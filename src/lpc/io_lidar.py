"""LiDAR point cloud loading, CRS/WKT extraction, vertical unit conversion, cropping, and thinning."""

from __future__ import annotations

import logging
import math
from dataclasses import dataclass
from pathlib import Path

import laspy
import numpy as np
from matplotlib.path import Path as MplPath
from pyproj import CRS, Transformer

from lpc.crs import (
    crs_from_user_string,
    detect_vertical_units,
    extract_horizontal_crs,
    format_crs_short,
    normalize_vertical_units,
    vertical_unit_factor,
)
from lpc.validate import PointCloudStats, require_file, validate_point_cloud_arrays

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PointCloud:
    """In-memory point cloud with coordinates (Z in meters) and optional classification."""

    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    classification: np.ndarray | None
    crs: CRS  # horizontal CRS
    source_path: Path
    stats: PointCloudStats
    raw_crs_description: str = ""
    vertical_units_used: str = "meters"
    vertical_units_source: str = ""
    vertical_scale_factor: float = 1.0
    raw_point_count: int = 0
    cropped_point_count: int | None = None
    thinned_from_count: int | None = None

    @property
    def n_points(self) -> int:
        return int(len(self.x))


def _extract_wkt_from_vlrs(las: laspy.LasData) -> str | None:
    """Return WKT string from LASF_Projection WKT VLR (record_id 2112) if present."""
    for vlr in getattr(las.header, "vlrs", []):
        if getattr(vlr, "record_id", None) == 2112 or type(vlr).__name__ == "WktCoordinateSystemVlr":
            wkt = getattr(vlr, "string", None)
            if isinstance(wkt, str) and wkt.strip():
                return wkt.strip("\x00 ").strip()
    return None


def _extract_vertical_geokey(las: laspy.LasData) -> int | None:
    """Return VerticalUnitsGeoKey (4099) from GeoKeyDirectoryVlr if present."""
    for vlr in getattr(las.header, "vlrs", []):
        geo_keys = getattr(vlr, "geo_keys", None)
        if not geo_keys:
            continue
        for gk in geo_keys:
            if getattr(gk, "id", None) == 4099 and getattr(gk, "tiff_tag_location", 0) == 0:
                return int(gk.value_offset)
    return None


def _extract_crs_info(
    las: laspy.LasData,
    *,
    override: str | None,
) -> tuple[CRS | None, CRS | None, str | None, int | None]:
    """Extract CRS metadata from LAS header or explicit override.

    Returns ``(effective_crs, embedded_crs, raw_wkt, geokey_vertical_unit)``.
    """
    raw_wkt = _extract_wkt_from_vlrs(las)
    geokey_vunit = _extract_vertical_geokey(las)

    embedded_crs: CRS | None = None
    try:
        parsed = las.header.parse_crs()
        if parsed is not None:
            embedded_crs = CRS.from_user_input(parsed)
    except Exception as exc:  # pragma: no cover - depends on laspy/file internals
        logger.debug("las.header.parse_crs() failed: %s", exc)

    if embedded_crs is None and raw_wkt:
        try:
            embedded_crs = CRS.from_wkt(raw_wkt)
            logger.info("Parsed CRS from LAS WKT VLR (record_id 2112).")
        except Exception as exc:
            logger.warning("Failed to parse LAS WKT VLR: %s", exc)

    override_crs = crs_from_user_string(override)
    effective_crs = override_crs if override_crs is not None else embedded_crs
    return effective_crs, embedded_crs, raw_wkt, geokey_vunit


def _crop_to_wgs84_bbox(
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    classification: np.ndarray | None,
    *,
    horiz_crs: CRS,
    bbox: list[float],
) -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray | None]:
    """Crop point cloud arrays to a WGS84 [south, west, north, east] bounding box."""
    south, west, north, east = bbox
    if horiz_crs.is_geographic:
        mask = (x >= west) & (x <= east) & (y >= south) & (y <= north)
    else:
        # Sample the WGS84 bbox boundary densely enough to handle rotated projections (e.g. Albers)
        n_edge = 16
        lons = np.concatenate(
            [
                np.linspace(west, east, n_edge),
                np.full(n_edge, east),
                np.linspace(east, west, n_edge),
                np.full(n_edge, west),
            ]
        )
        lats = np.concatenate(
            [
                np.full(n_edge, south),
                np.linspace(south, north, n_edge),
                np.full(n_edge, north),
                np.linspace(north, south, n_edge),
            ]
        )
        tr = Transformer.from_crs(CRS.from_epsg(4326), horiz_crs, always_xy=True)
        px, py = tr.transform(lons, lats)
        poly_xy = np.column_stack([px, py])
        min_px, max_px = float(np.min(px)), float(np.max(px))
        min_py, max_py = float(np.min(py)), float(np.max(py))

        # Fast axis-aligned prefilter, then exact polygon test
        box_mask = (x >= min_px) & (x <= max_px) & (y >= min_py) & (y <= max_py)
        mask = np.zeros(len(x), dtype=bool)
        if np.any(box_mask):
            inside = MplPath(poly_xy).contains_points(np.column_stack([x[box_mask], y[box_mask]]))
            mask[np.where(box_mask)[0][inside]] = True

    kept = int(np.count_nonzero(mask))
    if kept == 0:
        raise ValueError(
            f"Point cloud bbox crop {bbox} left 0 points (of {len(x)}). "
            "Check that bbox [south, west, north, east] overlaps the tile."
        )
    logger.info("Cropped point cloud to bbox %s: kept %d of %d points.", bbox, kept, len(x))
    x = x[mask]
    y = y[mask]
    z = z[mask]
    if classification is not None:
        classification = classification[mask]
    return x, y, z, classification


def load_point_cloud(
    path: str | Path,
    *,
    source_crs_override: str | None = None,
    vertical_units: str = "auto",
    bbox: list[float] | None = None,
    max_points: int | None = None,
) -> PointCloud:
    """Load a LAS/LAZ point cloud.

    Parameters
    ----------
    path:
        Path to a ``.las`` or ``.laz`` file.
    source_crs_override:
        Optional CRS string to use when the file lacks an embedded CRS.
    vertical_units:
        ``"auto"`` (detect from CRS/VLR, fallback meters) or explicit
        ``"meters"``, ``"feet"``, or ``"us_survey_feet"``.
    bbox:
        Optional WGS84 ``[south, west, north, east]`` crop bounds.
    max_points:
        Optional maximum point count; if exceeded, points are thinned
        deterministically by stride before downstream processing.
    """
    path = require_file(Path(path), label="Point cloud")
    norm_vunits = normalize_vertical_units(vertical_units)

    logger.info("Reading point cloud: %s", path)
    las = laspy.read(str(path))

    x = np.asarray(las.x, dtype=float)
    y = np.asarray(las.y, dtype=float)
    z = np.asarray(las.z, dtype=float)
    raw_point_count = int(len(x))

    classification: np.ndarray | None = None
    if "classification" in list(las.point_format.dimension_names):
        classification = np.asarray(las.classification, dtype=np.uint8)
    else:
        logger.warning("Point cloud has no classification dimension; will use height-above-ground fallback.")

    effective_crs, embedded_crs, raw_wkt, geokey_vunit = _extract_crs_info(
        las, override=source_crs_override
    )
    if effective_crs is None:
        validate_point_cloud_arrays(x, y, z, source_crs=None)  # raises missing CRS error

    assert effective_crs is not None
    raw_crs_desc = format_crs_short(effective_crs)
    horiz_crs = extract_horizontal_crs(effective_crs)

    # Validate finite + coordinate sanity on raw coordinates
    validate_point_cloud_arrays(x, y, z, source_crs=horiz_crs)

    # Filter to finite points consistently across arrays
    finite = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    if not np.all(finite):
        x, y, z = x[finite], y[finite], z[finite]
        if classification is not None:
            classification = classification[finite]

    # Vertical units detection and conversion to meters
    if norm_vunits == "auto":
        # Prefer embedded CRS/VLR metadata if override is purely horizontal
        unit_crs = embedded_crs if (embedded_crs is not None and (embedded_crs.is_compound or embedded_crs.is_vertical)) else effective_crs
        vunit_used, vfactor, vsource = detect_vertical_units(
            unit_crs, raw_wkt=raw_wkt, geokey_vertical_unit=geokey_vunit
        )
    else:
        vunit_used = norm_vunits
        vfactor = vertical_unit_factor(norm_vunits)
        vsource = f"configured vertical_units={norm_vunits}"

    if abs(vfactor - 1.0) > 1e-12:
        logger.info(
            "Converting point cloud Z from %s to meters (factor=%.10f; %s).",
            vunit_used,
            vfactor,
            vsource,
        )
        z = z * vfactor
    else:
        logger.info("Point cloud vertical units: %s (%s).", vunit_used, vsource)

    # Optional WGS84 bbox crop
    cropped_count: int | None = None
    if bbox is not None:
        x, y, z, classification = _crop_to_wgs84_bbox(
            x, y, z, classification, horiz_crs=horiz_crs, bbox=bbox
        )
        cropped_count = int(len(x))

    # Optional point-count / thinning guard
    thinned_from: int | None = None
    if max_points is not None and len(x) > max_points:
        thinned_from = int(len(x))
        step = int(math.ceil(len(x) / max_points))
        x = x[::step]
        y = y[::step]
        z = z[::step]
        if classification is not None:
            classification = classification[::step]
        logger.warning(
            "Point cloud has %d points (> max_points=%d); thinned deterministically by stride %d to %d points.",
            thinned_from,
            max_points,
            step,
            len(x),
        )

    stats = validate_point_cloud_arrays(x, y, z, source_crs=horiz_crs)

    return PointCloud(
        x=x,
        y=y,
        z=z,
        classification=classification,
        crs=horiz_crs,
        source_path=path,
        stats=stats,
        raw_crs_description=raw_crs_desc,
        vertical_units_used=vunit_used,
        vertical_units_source=vsource,
        vertical_scale_factor=vfactor,
        raw_point_count=raw_point_count,
        cropped_point_count=cropped_count,
        thinned_from_count=thinned_from,
    )
