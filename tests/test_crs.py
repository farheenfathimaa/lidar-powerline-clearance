"""Tests for CRS estimation and reprojection."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
import pytest
from pyproj import CRS
from shapely.geometry import Point

from lpc.crs import (
    INTL_FOOT_TO_M,
    US_SURVEY_FOOT_TO_M,
    choose_target_crs,
    detect_vertical_units,
    ensure_projected_metric,
    estimate_utm_crs,
    extract_horizontal_crs,
    format_crs_short,
    normalize_vertical_units,
    reproject_gdf,
    reproject_points,
    vertical_unit_factor,
)


def test_estimate_utm_crs_northern_hemisphere() -> None:
    # Fort Collins, CO area (lon, lat)
    crs = estimate_utm_crs(lon=-105.08, lat=40.58)
    assert crs.to_epsg() == 32613  # UTM zone 13N


def test_estimate_utm_crs_southern_hemisphere() -> None:
    # Somewhere in Australia
    crs = estimate_utm_crs(lon=151.2, lat=-33.9)
    assert crs.to_epsg() == 32756  # UTM zone 56S


def test_reproject_points_round_trip() -> None:
    src = CRS.from_epsg(4326)
    tgt = CRS.from_epsg(32613)

    x = np.array([-105.0, -105.1, -105.05])
    y = np.array([40.0, 40.1, 40.05])
    z = np.array([100.0, 110.0, 105.0])

    x2, y2, z2 = reproject_points(x, y, z, source_crs=src, target_crs=tgt)
    x3, y3, z3 = reproject_points(x2, y2, z2, source_crs=tgt, target_crs=src)

    assert np.allclose(x3, x, atol=1e-7)
    assert np.allclose(y3, y, atol=1e-7)
    assert np.allclose(z3, z, atol=1e-9)  # z should be unchanged


def test_reproject_gdf_round_trip() -> None:
    gdf = gpd.GeoDataFrame(
        {"id": [1]},
        geometry=[Point(-105.0, 40.0)],
        crs="EPSG:4326",
    )
    projected = reproject_gdf(gdf, CRS.from_epsg(32613))
    assert projected.crs.to_epsg() == 32613
    back = reproject_gdf(projected, CRS.from_epsg(4326))
    assert np.isclose(back.geometry.iloc[0].x, -105.0, atol=1e-7)
    assert np.isclose(back.geometry.iloc[0].y, 40.0, atol=1e-7)


def test_choose_target_crs_prefers_projected_data() -> None:
    crs = choose_target_crs(
        target_crs=None,
        data_crs=CRS.from_epsg(32613),
        sample_lon=-105.0,
        sample_lat=40.0,
    )
    assert crs.to_epsg() == 32613


def test_choose_target_crs_estimates_utm_for_geographic() -> None:
    crs = choose_target_crs(
        target_crs=None,
        data_crs=CRS.from_epsg(4326),
        sample_lon=-105.0,
        sample_lat=40.0,
    )
    assert crs.is_projected
    assert crs.to_epsg() == 32613


def test_ensure_projected_metric_rejects_geographic() -> None:
    try:
        ensure_projected_metric(CRS.from_epsg(4326), label="Test")
    except ValueError as e:
        assert "geographic" in str(e).lower()
    else:
        raise AssertionError("Expected ValueError for geographic CRS")


def test_extract_horizontal_crs_from_compound_wkt() -> None:
    # Real-world USGS 3DEP style compound WKT: NAD83(2011) / Conus Albers + NAVD88 (m)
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
    compound = CRS.from_wkt(wkt)
    assert compound.is_compound
    horiz = extract_horizontal_crs(compound)
    assert not horiz.is_compound
    assert horiz.is_projected
    assert "Albers" in horiz.name

    unit, factor, _desc = detect_vertical_units(compound)
    assert unit == "meters"
    assert factor == pytest.approx(1.0)


def test_detect_vertical_units_feet_and_us_survey_feet() -> None:
    # Compound CRS with NAD83 / Oregon North (ft) + NAVD88 height (ftUS)
    compound_ft_us = CRS.from_user_input("EPSG:2913+6360")  # OR North ft + NAVD88 (ftUS)
    unit, factor, _ = detect_vertical_units(compound_ft_us)
    assert unit == "us_survey_feet"
    assert factor == pytest.approx(US_SURVEY_FOOT_TO_M)

    # GeoKey fallback
    u_ft, f_ft, _ = detect_vertical_units(None, geokey_vertical_unit=9002)
    assert u_ft == "feet"
    assert f_ft == pytest.approx(INTL_FOOT_TO_M)

    u_us, f_us, _ = detect_vertical_units(None, geokey_vertical_unit=9003)
    assert u_us == "us_survey_feet"
    assert f_us == pytest.approx(US_SURVEY_FOOT_TO_M)

    # WKT fallback
    wkt_ft = 'VERT_CS["NAVD88 height (ft)",VERT_DATUM["North American Vertical Datum 1988",2005],UNIT["foot",0.3048]]'
    u_wkt, f_wkt, _ = detect_vertical_units(None, raw_wkt=wkt_ft)
    assert u_wkt == "feet"
    assert f_wkt == pytest.approx(0.3048)


def test_choose_target_crs_falls_back_to_utm_for_feet_crs() -> None:
    # EPSG:2913 is NAD83(HARN) / Oregon North (ft) -> non-metric horizontal CRS
    feet_crs = CRS.from_epsg(2913)
    target = choose_target_crs(
        target_crs=None,
        data_crs=feet_crs,
        sample_lon=-122.66,
        sample_lat=45.51,
    )
    assert target.to_epsg() == 32610  # UTM zone 10N in meters
    assert "32610" in format_crs_short(target)


def test_vertical_unit_normalization_and_factors() -> None:
    assert normalize_vertical_units("ft") == "feet"
    assert normalize_vertical_units("US-ft") == "us_survey_feet"
    assert vertical_unit_factor("feet") == pytest.approx(0.3048)
    assert vertical_unit_factor("us_survey_feet") == pytest.approx(1200.0 / 3937.0)
    with pytest.raises(ValueError):
        normalize_vertical_units("furlongs")
