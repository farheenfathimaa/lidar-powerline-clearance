"""Shared test fixtures."""

from __future__ import annotations

import json
from pathlib import Path

import pytest


@pytest.fixture()
def sample_geojson_path(tmp_path: Path) -> Path:
    """Create a tiny valid power-line GeoJSON in WGS84."""
    data = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"id": "t1", "power": "line"},
                "geometry": {
                    "type": "LineString",
                    "coordinates": [[-105.0, 40.0], [-104.99, 40.0]],
                },
            }
        ],
    }
    path = tmp_path / "lines.geojson"
    path.write_text(json.dumps(data), encoding="utf-8")
    return path
