"""Tests for 3D point-to-segment distance."""

from __future__ import annotations

import numpy as np

from lpc.distance import point_to_segment_distance_3d


def test_point_projects_onto_middle_of_segment() -> None:
    # Segment along X axis from (0,0,0) to (10,0,0), point above middle
    points = np.array([[5.0, 3.0, 4.0]])
    a = np.array([0.0, 0.0, 0.0])
    b = np.array([10.0, 0.0, 0.0])

    dist, t, closest = point_to_segment_distance_3d(points, a, b)

    assert np.isclose(dist[0], 5.0)  # sqrt(3^2 + 4^2)
    assert np.isclose(t[0], 0.5)
    assert np.allclose(closest[0], [5.0, 0.0, 0.0])


def test_point_closest_to_start_endpoint() -> None:
    points = np.array([[-2.0, 0.0, 0.0]])
    a = np.array([0.0, 0.0, 0.0])
    b = np.array([10.0, 0.0, 0.0])

    dist, t, closest = point_to_segment_distance_3d(points, a, b)

    assert np.isclose(dist[0], 2.0)
    assert np.isclose(t[0], 0.0)
    assert np.allclose(closest[0], [0.0, 0.0, 0.0])


def test_point_closest_to_end_endpoint() -> None:
    points = np.array([[12.0, 0.0, 0.0]])
    a = np.array([0.0, 0.0, 0.0])
    b = np.array([10.0, 0.0, 0.0])

    dist, t, closest = point_to_segment_distance_3d(points, a, b)

    assert np.isclose(dist[0], 2.0)
    assert np.isclose(t[0], 1.0)
    assert np.allclose(closest[0], [10.0, 0.0, 0.0])


def test_perpendicular_distance_vertical_segment() -> None:
    # Vertical segment at origin from z=0 to z=10
    points = np.array([[3.0, 4.0, 5.0], [0.0, 0.0, 5.0]])
    a = np.array([0.0, 0.0, 0.0])
    b = np.array([0.0, 0.0, 10.0])

    dist, t, closest = point_to_segment_distance_3d(points, a, b)

    assert np.isclose(dist[0], 5.0)
    assert np.isclose(t[0], 0.5)
    assert np.allclose(closest[0], [0.0, 0.0, 5.0])

    assert np.isclose(dist[1], 0.0)
    assert np.isclose(t[1], 0.5)
    assert np.allclose(closest[1], [0.0, 0.0, 5.0])


def test_degenerate_segment() -> None:
    points = np.array([[3.0, 4.0, 0.0]])
    a = np.array([0.0, 0.0, 0.0])
    b = np.array([0.0, 0.0, 0.0])

    dist, t, closest = point_to_segment_distance_3d(points, a, b)

    assert np.isclose(dist[0], 5.0)
    assert np.isclose(t[0], 0.0)
    assert np.allclose(closest[0], [0.0, 0.0, 0.0])


def test_vectorised_multiple_points() -> None:
    # Diagonal segment (0,0,0)-(10,10,10)
    a = np.array([0.0, 0.0, 0.0])
    b = np.array([10.0, 10.0, 10.0])
    points = np.array(
        [
            [0.0, 0.0, 0.0],    # at start
            [10.0, 10.0, 10.0],  # at end
            [5.0, 5.0, 5.0],     # on segment
            [5.0, 5.0, 0.0],     # perpendicular-ish
        ]
    )
    dist, t, closest = point_to_segment_distance_3d(points, a, b)

    assert np.allclose(dist[:3], [0.0, 0.0, 0.0], atol=1e-9)
    assert np.isclose(t[0], 0.0)
    assert np.isclose(t[1], 1.0)
    assert np.isclose(t[2], 0.5)
    # For the last point, closest should be on the segment and distance > 0
    assert dist[3] > 0
    # Closest point should be the projection: t = (5+5+0)/300*...? compute manually
    # t_raw = dot([5,5,0],[10,10,10]) / dot([10,10,10],[10,10,10]) = 100/300 = 1/3
    assert np.isclose(t[3], 1 / 3)
    assert np.allclose(closest[3], [10 / 3, 10 / 3, 10 / 3])
