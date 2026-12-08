"""Tests for CRS estimation and reprojection."""

from __future__ import annotations

import geopandas as gpd
import numpy as np
from pyproj import CRS
from shapely.geometry import Point

from lpc.crs import (
    choose_target_crs,
    ensure_projected_metric,
    estimate_utm_crs,
    reproject_gdf,
    reproject_points,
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
