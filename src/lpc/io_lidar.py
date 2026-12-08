"""LiDAR point cloud loading."""

from __future__ import annotations

import logging
from dataclasses import dataclass
from pathlib import Path

import laspy
import numpy as np
from pyproj import CRS

from lpc.crs import crs_from_user_string
from lpc.validate import PointCloudStats, require_file, validate_point_cloud_arrays

logger = logging.getLogger(__name__)


@dataclass(slots=True)
class PointCloud:
    """In-memory point cloud with coordinates and optional classification."""

    x: np.ndarray
    y: np.ndarray
    z: np.ndarray
    classification: np.ndarray | None
    crs: CRS
    source_path: Path
    stats: PointCloudStats

    @property
    def n_points(self) -> int:
        return int(len(self.x))


def _extract_crs(las: laspy.LasData, *, override: str | None) -> CRS | None:
    """Extract CRS from LAS header or use an explicit override."""
    override_crs = crs_from_user_string(override)
    if override_crs is not None:
        return override_crs
    # laspy >=2 provides header.parse_crs(); it may return None.
    try:
        crs = las.header.parse_crs()
    except Exception as exc:  # pragma: no cover - depends on laspy/file internals
        logger.debug("Failed to parse CRS from LAS header: %s", exc)
        crs = None
    if crs is None:
        return None
    # Normalize to pyproj.CRS
    try:
        return CRS.from_user_input(crs)
    except Exception:  # pragma: no cover
        return None


def load_point_cloud(path: str | Path, *, source_crs_override: str | None = None) -> PointCloud:
    """Load a LAS/LAZ point cloud.

    Parameters
    ----------
    path:
        Path to a ``.las`` or ``.laz`` file.
    source_crs_override:
        Optional CRS string to use when the file lacks an embedded CRS.
    """
    path = require_file(Path(path), label="Point cloud")

    logger.info("Reading point cloud: %s", path)
    las = laspy.read(str(path))

    x = np.asarray(las.x, dtype=float)
    y = np.asarray(las.y, dtype=float)
    z = np.asarray(las.z, dtype=float)

    classification: np.ndarray | None = None
    # classification may be missing in some files; also handle all-zero as "unclassified".
    if "classification" in list(las.point_format.dimension_names):
        classification = np.asarray(las.classification, dtype=np.uint8)
    else:
        logger.warning("Point cloud has no classification dimension; will use height-above-ground fallback.")

    crs = _extract_crs(las, override=source_crs_override)
    stats = validate_point_cloud_arrays(x, y, z, source_crs=crs)

    # Filter to finite points consistently across arrays
    finite = np.isfinite(x) & np.isfinite(y) & np.isfinite(z)
    if not np.all(finite):
        x, y, z = x[finite], y[finite], z[finite]
        if classification is not None:
            classification = classification[finite]

    assert crs is not None  # validate_point_cloud_arrays raised if missing
    return PointCloud(
        x=x,
        y=y,
        z=z,
        classification=classification,
        crs=crs,
        source_path=path,
        stats=stats,
    )
