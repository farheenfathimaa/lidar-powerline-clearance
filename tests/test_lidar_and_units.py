"""Tests for LAS/LAZ loading: WKT VLR, compound CRS, vertical units, bbox crop, thinning."""

from __future__ import annotations

from pathlib import Path

import laspy
import numpy as np
import pytest
from pyproj import CRS, Transformer

from lpc.crs import INTL_FOOT_TO_M, US_SURVEY_FOOT_TO_M
from lpc.io_lidar import load_point_cloud


def _write_test_las(
    path: Path,
    *,
    x: np.ndarray,
    y: np.ndarray,
    z: np.ndarray,
    classification: np.ndarray | None = None,
    crs_wkt: str | None = None,
    crs_epsg: int | None = None,
) -> Path:
    header = laspy.LasHeader(point_format=6, version="1.4")
    header.offsets = [float(np.floor(np.min(x))), float(np.floor(np.min(y))), 0.0]
    header.scales = [0.01, 0.01, 0.01]
    if crs_wkt is not None:
        header.add_crs(CRS.from_wkt(crs_wkt))
    elif crs_epsg is not None:
        header.add_crs(CRS.from_epsg(crs_epsg))

    las = laspy.LasData(header)
    las.x = x
    las.y = y
    las.z = z
    if classification is not None:
        las.classification = classification
    las.write(str(path))
    return path


def test_load_point_cloud_compound_wkt_vlr(tmp_path: Path) -> None:
    wkt = (
        'COMPD_CS["NAD83(2011) / Conus Albers + NAVD88 height - Geoid12B (m)",'
        'PROJCS["NAD83(2011) / Conus Albers",GEOGCS["NAD83(2011)",'
        'DATUM["NAD83 (National Spatial Reference System 2011)",'
        'SPHEROID["GRS 1980",6378137,298.257222101]],'
        'PRIMEM["Greenwich",0],UNIT["degree",0.0174532925199433]],'
        'PROJECTION["Albers_Conic_Equal_Area"],PARAMETER["standard_parallel_1",29.5],'
        'PARAMETER["standard_parallel_2",45.5],PARAMETER["latitude_of_center",23],'
        'PARAMETER["longitude_of_center",-96],PARAMETER["false_easting",0],'
        'PARAMETER["false_northing",0],UNIT["meter",1],AXIS["X",EAST],AXIS["Y",NORTH]],'
        'VERT_CS["NAVD88 height - Geoid12B (m)",VERT_DATUM["North American Vertical Datum 1988",2005],'
        'UNIT["meter",1],AXIS["Up",UP]]]'
    )
    las_path = _write_test_las(
        tmp_path / "compound.las",
        x=np.array([-2056500.0, -2056400.0]),
        y=np.array([2792400.0, 2792500.0]),
        z=np.array([50.0, 60.0]),
        classification=np.array([2, 1], dtype=np.uint8),
        crs_wkt=wkt,
    )
    pc = load_point_cloud(las_path)
    assert not pc.crs.is_compound
    assert pc.crs.is_projected
    assert "Albers" in pc.crs.name
    assert pc.vertical_units_used == "meters"
    assert pc.vertical_scale_factor == pytest.approx(1.0)
    assert np.allclose(pc.z, [50.0, 60.0])


def test_load_point_cloud_converts_us_survey_feet_from_compound_crs(tmp_path: Path) -> None:
    compound_ft_us = CRS.from_user_input("EPSG:2913+6360")
    las_path = _write_test_las(
        tmp_path / "or_feet.las",
        x=np.array([7645000.0, 7645100.0]),
        y=np.array([680000.0, 680100.0]),
        z=np.array([100.0, 200.0]),
        crs_wkt=compound_ft_us.to_wkt(),
    )
    pc = load_point_cloud(las_path, vertical_units="auto")
    assert pc.vertical_units_used == "us_survey_feet"
    assert pc.vertical_scale_factor == pytest.approx(US_SURVEY_FOOT_TO_M)
    assert np.allclose(pc.z, [100.0 * US_SURVEY_FOOT_TO_M, 200.0 * US_SURVEY_FOOT_TO_M], atol=1e-4)


def test_load_point_cloud_explicit_vertical_units_feet(tmp_path: Path) -> None:
    las_path = _write_test_las(
        tmp_path / "intl_feet.las",
        x=np.array([500000.0, 500010.0]),
        y=np.array([4410000.0, 4410010.0]),
        z=np.array([100.0, 150.0]),
        crs_epsg=32613,
    )
    pc = load_point_cloud(las_path, vertical_units="feet")
    assert pc.vertical_units_used == "feet"
    assert pc.vertical_scale_factor == pytest.approx(INTL_FOOT_TO_M)
    assert np.allclose(pc.z, [30.48, 45.72], atol=1e-4)


def test_load_point_cloud_bbox_crop_and_empty_error(tmp_path: Path) -> None:
    # Build points in EPSG:32610 (Portland OR area) around (-122.66, 45.505)
    tr = Transformer.from_crs(CRS.from_epsg(4326), CRS.from_epsg(32610), always_xy=True)
    lons = np.array([-122.665, -122.660, -122.655, -122.650])
    lats = np.array([45.502, 45.505, 45.508, 45.512])
    px, py = tr.transform(lons, lats)

    las_path = _write_test_las(
        tmp_path / "crop.las",
        x=px,
        y=py,
        z=np.array([10.0, 20.0, 30.0, 40.0]),
        crs_epsg=32610,
    )
    pc = load_point_cloud(las_path, bbox=[45.504, -122.662, 45.509, -122.654])
    assert pc.raw_point_count == 4
    assert pc.cropped_point_count == 2
    assert pc.n_points == 2
    assert np.allclose(pc.z, [20.0, 30.0])

    with pytest.raises(ValueError, match="left 0 points"):
        load_point_cloud(las_path, bbox=[40.0, -105.1, 40.1, -105.0])


def test_load_point_cloud_max_points_thinning_guard(tmp_path: Path) -> None:
    n = 100
    las_path = _write_test_las(
        tmp_path / "dense.las",
        x=np.linspace(500000.0, 500100.0, n),
        y=np.linspace(4410000.0, 4410100.0, n),
        z=np.linspace(100.0, 110.0, n),
        classification=np.full(n, 5, dtype=np.uint8),
        crs_epsg=32613,
    )
    pc = load_point_cloud(las_path, max_points=30)
    assert pc.raw_point_count == 100
    assert pc.thinned_from_count == 100
    # ceil(100 / 30) = 4 -> 100[::4] = 25 points
    assert pc.n_points == 25
    assert pc.classification is not None
    assert len(pc.classification) == 25
