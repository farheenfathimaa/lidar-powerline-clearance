"""Synthetic demo data generator and offline demo runner."""

from __future__ import annotations

import json
import logging
from pathlib import Path

import laspy
import numpy as np
from pyproj import CRS

from lpc.pipeline import PipelineResult, run_pipeline

logger = logging.getLogger(__name__)

# Demo uses a local projected metric CRS to keep coordinates simple and offline.
DEMO_CRS_EPSG = 32613  # UTM zone 13N (metres)


def _make_synthetic_points() -> tuple[np.ndarray, np.ndarray, np.ndarray, np.ndarray]:
    """Create synthetic point cloud arrays (x, y, z, classification).

    Layout:
    - Ground points (class 2) on a grid at ~100 m elevation.
    - Vegetation points (class 5) in a patch.
    - A few "encroaching" vegetation points planted near the power line at high
      elevation so they will be flagged by the default 6 m clearance limit.
    """
    rng = np.random.default_rng(42)

    # Ground grid
    gx = np.arange(500000, 500121, 5, dtype=float)
    gy = np.arange(4410000, 4410081, 5, dtype=float)
    gx_grid, gy_grid = np.meshgrid(gx, gy)
    gx_flat = gx_grid.ravel()
    gy_flat = gy_grid.ravel()
    gz_flat = 100.0 + 0.2 * rng.standard_normal(len(gx_flat))
    g_class = np.full(len(gx_flat), 2, dtype=np.uint8)  # ground

    # Vegetation patch (safe, lower trees) away from worst spot but still in corridor
    n_veg = 250
    vx = rng.uniform(500005, 500115, n_veg)
    vy = rng.uniform(4410005, 4410075, n_veg)
    # heights 2-6m above ground => z 102-106, safely below conductor (~112m at ends)
    vz = 100.0 + rng.uniform(2.0, 6.0, n_veg)
    v_class = np.full(n_veg, 5, dtype=np.uint8)  # high vegetation

    # Encroaching vegetation near the line (planted). The line runs east-west at y=4410040
    # from x=500010 to x=500110. Conductor is ~112m at ends and ~111m at mid-span (sag 1m).
    # Plant points at z ~109-111.5 near mid-span => clearance ~0 to 2m (flagged).
    enc_x = np.array([500055, 500058, 500060, 500062, 500065, 500060, 500059, 500061], dtype=float)
    enc_y = np.array([4410040, 4410040.5, 4410039.5, 4410040.2, 4410040, 4410041, 4410039, 4410040.3], dtype=float)
    enc_z = np.array([110.8, 110.5, 111.0, 110.7, 110.2, 109.8, 110.6, 111.2], dtype=float)
    enc_class = np.full(len(enc_x), 5, dtype=np.uint8)

    # A couple of points just above the limit (should NOT be flagged at 6m limit)
    safe_x = np.array([500020, 500100], dtype=float)
    safe_y = np.array([4410040, 4410040], dtype=float)
    safe_z = np.array([104.0, 104.5], dtype=float)  # ~7-8m clearance
    safe_class = np.full(len(safe_x), 5, dtype=np.uint8)

    x = np.concatenate([gx_flat, vx, enc_x, safe_x])
    y = np.concatenate([gy_flat, vy, enc_y, safe_y])
    z = np.concatenate([gz_flat, vz, enc_z, safe_z])
    cls = np.concatenate([g_class, v_class, enc_class, safe_class])
    return x, y, z, cls


def write_synthetic_las(path: Path) -> Path:
    """Write a synthetic LAS 1.2 point cloud with CRS EPSG:32613."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    x, y, z, cls = _make_synthetic_points()

    header = laspy.LasHeader(point_format=3, version="1.2")
    header.offsets = [np.floor(np.min(x)), np.floor(np.min(y)), 0.0]
    header.scales = [0.01, 0.01, 0.01]
    # Set CRS
    crs = CRS.from_epsg(DEMO_CRS_EPSG)
    header.add_crs(crs)

    las = laspy.LasData(header)
    las.x = x
    las.y = y
    las.z = z
    las.classification = cls
    # Add intensity/return number defaults (optional but nice)
    las.intensity = np.full(len(x), 100, dtype=np.uint16)
    las.return_number = np.ones(len(x), dtype=np.uint8)
    las.number_of_returns = np.ones(len(x), dtype=np.uint8)

    las.write(str(path))
    logger.info("Wrote synthetic LAS: %s (%d points)", path, len(x))
    return path


def write_synthetic_powerline_geojson(path: Path) -> Path:
    """Write a synthetic power line GeoJSON in EPSG:32613 coordinates.

    Note: GeoJSON is usually WGS84, but this demo declares its CRS explicitly
    and the pipeline accepts a configured source CRS. This keeps the demo fully
    offline and avoids geographic coordinate math.
    """
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    feature = {
        "type": "FeatureCollection",
        "name": "demo_powerline",
        "crs": {
            "type": "name",
            "properties": {"name": "urn:ogc:def:crs:EPSG::32613"},
        },
        "features": [
            {
                "type": "Feature",
                "properties": {"id": "demo_span_1", "power": "line", "name": "Demo Line"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [
                        [500010.0, 4410040.0],
                        [500110.0, 4410040.0],
                    ],
                },
            }
        ],
    }
    path.write_text(json.dumps(feature, indent=2), encoding="utf-8")
    logger.info("Wrote synthetic power line GeoJSON: %s", path)
    return path


def write_demo_config(config_path: Path, *, las_path: Path, lines_path: Path, output_dir: Path) -> Path:
    """Write a demo YAML config."""
    config_path = Path(config_path)
    config_path.parent.mkdir(parents=True, exist_ok=True)
    content = f"""# Demo config (synthetic data, runs fully offline)
point_cloud: "{las_path.as_posix()}"
power_lines: "{lines_path.as_posix()}"
output_dir: "{output_dir.as_posix()}"

clearance_limit_m: 6.0
assumed_conductor_height_m: 12.0
sag_m: 1.0
vegetation_class_codes: [3, 4, 5]

# Fallback settings (not used because demo LAS is classified)
unclassified_veg_height_min_m: 2.0
unclassified_veg_height_max_m: 60.0
ground_sample_cell_m: 25.0

# CRS
target_crs: "EPSG:32613"
source_point_cloud_crs: null
source_power_lines_crs: "EPSG:32613"

candidate_radius_m: 25.0
cluster_distance_m: 3.0
overpass_bounding_box: null
"""
    config_path.write_text(content, encoding="utf-8")
    logger.info("Wrote demo config: %s", config_path)
    return config_path


def run_demo(output_dir: str | Path = "output/demo") -> PipelineResult:
    """Generate synthetic data and run the full pipeline offline.

    Returns the :class:`PipelineResult` so tests can assert on it.
    """
    output_dir = Path(output_dir).resolve()
    data_dir = output_dir / "synthetic_data"
    las_path = write_synthetic_las(data_dir / "demo_points.las")
    lines_path = write_synthetic_powerline_geojson(data_dir / "demo_powerline.geojson")
    config_path = write_demo_config(
        output_dir / "demo_config.yaml",
        las_path=las_path,
        lines_path=lines_path,
        output_dir=output_dir,
    )

    # Load config through the normal loader to exercise that path too.
    from lpc.config import load_config

    cfg = load_config(config_path)
    logger.info("Running demo pipeline...")
    result = run_pipeline(cfg)
    logger.info("Demo complete. Outputs in %s", output_dir)
    return result
