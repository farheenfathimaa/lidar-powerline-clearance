"""Tests for vegetation selection and ground estimation."""

from __future__ import annotations

import numpy as np

from lpc.vegetation import estimate_ground_elevation, select_vegetation_points


def test_select_vegetation_by_classification() -> None:
    x = np.array([0.0, 1.0, 2.0, 3.0])
    y = np.array([0.0, 0.0, 0.0, 0.0])
    z = np.array([100.0, 105.0, 110.0, 120.0])
    cls = np.array([2, 5, 5, 6], dtype=np.uint8)  # ground, veg, veg, building

    sel = select_vegetation_points(
        classification=cls,
        vegetation_class_codes=[3, 4, 5],
        x=x,
        y=y,
        z=z,
    )
    assert sel.method == "classification"
    assert sel.mask.tolist() == [False, True, True, False]
    assert sel.height_above_ground is None


def test_select_vegetation_fallback_height_above_ground() -> None:
    # All-zero classification triggers fallback
    # ground points
    gx = np.linspace(0, 50, 20)
    gy = np.zeros(20)
    gz = np.full(20, 100.0)
    # vegetation points 5m above ground
    vx = np.array([10.0, 20.0, 30.0])
    vy = np.array([0.0, 0.0, 0.0])
    vz = np.array([105.0, 106.0, 103.0])
    # a high noise point
    nx = np.array([40.0])
    ny = np.array([0.0])
    nz = np.array([200.0])

    x = np.concatenate([gx, vx, nx])
    y = np.concatenate([gy, vy, ny])
    z = np.concatenate([gz, vz, nz])
    cls = np.zeros(len(x), dtype=np.uint8)  # unclassified

    sel = select_vegetation_points(
        classification=cls,
        vegetation_class_codes=[3, 4, 5],
        x=x,
        y=y,
        z=z,
        ground_cell_size_m=10.0,
        height_min_m=2.0,
        height_max_m=60.0,
    )
    assert sel.method == "height_above_ground"
    assert "fallback" in sel.reason.lower() or "unclassified" in sel.reason.lower()
    assert sel.height_above_ground is not None
    # the 3 veg points should be selected; ground and the 200m point should not
    # veg points are at indices 20,21,22; noise at 23
    assert bool(sel.mask[20]) is True
    assert bool(sel.mask[21]) is True
    assert bool(sel.mask[22]) is True
    assert bool(sel.mask[23]) is False


def test_select_vegetation_missing_classification() -> None:
    x = np.array([0.0, 1.0])
    y = np.array([0.0, 1.0])
    z = np.array([105.0, 100.0])
    sel = select_vegetation_points(
        classification=None,
        vegetation_class_codes=[5],
        x=x,
        y=y,
        z=z,
        ground_cell_size_m=10.0,
        height_min_m=2.0,
        height_max_m=60.0,
    )
    assert sel.method == "height_above_ground"


def test_estimate_ground_elevation_basic() -> None:
    # Simple: two cells, ground at 100 and 110
    x = np.array([0.0, 1.0, 50.0, 51.0, 10.0])
    y = np.array([0.0, 0.0, 0.0, 0.0, 0.0])
    z = np.array([100.0, 101.0, 110.0, 111.0, 105.0])
    ground = estimate_ground_elevation(x, y, z, cell_size_m=25.0)
    assert len(ground) == len(x)
    # First two points should be near 100, middle near 100 or 110 depending on cell
    assert ground[0] == 100.0
    assert ground[2] == 110.0


def test_estimate_ground_elevation_empty_cell_nearest_fallback() -> None:
    # Ground point only in cell (0,0) and (4,0); query point in empty cell (1,0)
    x = np.array([0.0, 26.0, 100.0])
    y = np.array([0.0, 0.0, 0.0])
    z = np.array([10.0, 15.0, 50.0])
    ground_mask = np.array([True, False, True])
    ground = estimate_ground_elevation(x, y, z, cell_size_m=25.0, ground_class_mask=ground_mask)
    assert ground[0] == 10.0
    assert ground[1] == 10.0  # nearest ground cell is (0,0)
    assert ground[2] == 50.0


def test_select_vegetation_hag_excludes_noise_and_bridge_classes() -> None:
    # Unclassified (1) at tree height should be kept; noise (7, 18) and bridge (17) excluded
    x = np.array([0.0, 1.0, 2.0, 3.0, 4.0])
    y = np.zeros(5)
    z = np.array([10.0, 20.0, 20.0, 20.0, 20.0])
    cls = np.array([2, 1, 7, 17, 18], dtype=np.uint8)

    sel = select_vegetation_points(
        classification=cls,
        vegetation_class_codes=[3, 4, 5],
        x=x,
        y=y,
        z=z,
        ground_cell_size_m=25.0,
        height_min_m=2.0,
        height_max_m=60.0,
    )
    assert sel.method == "height_above_ground"
    assert sel.mask.tolist() == [False, True, False, False, False]
