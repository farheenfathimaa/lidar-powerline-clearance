"""Tests for input validation and geometry repair."""

from __future__ import annotations

from pathlib import Path

import geopandas as gpd
import numpy as np
import pytest
from pyproj import CRS
from shapely.geometry import LineString

from lpc.validate import (
    check_coordinate_sanity,
    validate_and_repair_powerlines,
    validate_point_cloud_arrays,
)


def test_validate_point_cloud_catches_swapped_lon_lat() -> None:
    # Swapped: x looks like lat (40), y looks like lon (-105) for a geographic CRS
    x = np.array([40.0, 40.1])
    y = np.array([-105.0, -105.1])
    z = np.array([100.0, 101.0])
    crs = CRS.from_epsg(4326)

    with pytest.raises(ValueError, match="swap"):
        validate_point_cloud_arrays(x, y, z, source_crs=crs)


def test_validate_point_cloud_rejects_missing_crs() -> None:
    x = np.array([500000.0, 500001.0])
    y = np.array([4400000.0, 4400001.0])
    z = np.array([100.0, 101.0])

    with pytest.raises(ValueError, match="CRS is missing"):
        validate_point_cloud_arrays(x, y, z, source_crs=None)


def test_validate_point_cloud_rejects_empty() -> None:
    x = np.array([])
    y = np.array([])
    z = np.array([])
    with pytest.raises(ValueError, match="no points"):
        validate_point_cloud_arrays(x, y, z, source_crs=CRS.from_epsg(32613))


def test_check_coordinate_sanity_rejects_out_of_bounds_geographic() -> None:
    crs = CRS.from_epsg(4326)
    with pytest.raises(ValueError):
        check_coordinate_sanity(-200, -190, 40, 41, crs, label="Test")


def test_validate_and_repair_powerlines_repairs_invalid_geometry() -> None:
    # Self-intersecting "bow-tie" polygon-as-line is not directly a line, but we can
    # make an invalid LineString-like case via a bowtie LineString (self-crossing is invalid in some cases?)
    # More reliably: use a self-intersecting geometry - shapely LineString can be "simple" check.
    # We'll create a GeoDataFrame with one valid and one invalid geometry.
    # A common invalid geometry: a LineString that self-crosses is valid in shapely? depends.
    # Instead use a bowtie Polygon turned into a geometry that becomes invalid in some contexts,
    # but easier: construct an invalid geometry via shapely's polygon with self-intersection coords.
    from shapely.geometry import Polygon

    bowtie = Polygon([(0, 0), (1, 1), (1, 0), (0, 1), (0, 0)])  # self-intersecting
    assert not bowtie.is_valid

    # Wrap as a GeoDataFrame - our validator expects linework; make_valid may produce lines/collections.
    # Better test: include an invalid line-ish geometry by buffering to invalid then mixing.
    # Simpler: pass a GeoSeries with an invalid Polygon and also a valid LineString; the validator
    # should repair/drop as needed and keep valid linework.
    valid_line = LineString([(-105.0, 40.0), (-104.99, 40.0)])
    # Another case: a LineString is generally valid; to force invalid, use an empty/NaN-ish case.
    # Easier to test the repair path by including a self-intersecting polygon geometry that
    # make_valid will fix but then it will be dropped (not a line). So also include a valid line.
    gdf = gpd.GeoDataFrame(
        {"id": [1, 2]},
        geometry=[bowtie, valid_line],
        crs="EPSG:4326",
    )

    cleaned = validate_and_repair_powerlines(gdf, source_crs=CRS.from_epsg(4326))

    # The invalid bowtie (polygon) should be repaired/exploded but filtered to line types only;
    # the valid line should remain.
    assert len(cleaned) >= 1
    assert all(cleaned.geometry.is_valid)
    assert all(cleaned.geometry.type == "LineString")
    # ensure the valid line coordinates survived
    coords = list(cleaned.iloc[-1].geometry.coords)
    assert len(coords) >= 2


def test_validate_and_repair_powerlines_drops_empty_and_keeps_valid(tmp_path: Path) -> None:
    valid = LineString([(-105.0, 40.0), (-104.99, 40.0)])
    gdf = gpd.GeoDataFrame({"id": [1, 2]}, geometry=[None, valid], crs="EPSG:4326")
    cleaned = validate_and_repair_powerlines(gdf, source_crs=CRS.from_epsg(4326))
    assert len(cleaned) == 1
    assert cleaned.iloc[0].geometry.is_valid
