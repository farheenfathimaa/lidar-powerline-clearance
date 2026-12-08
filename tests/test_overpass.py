"""Tests for Overpass fetch/caching behavior (mocked)."""

from __future__ import annotations

import json
from pathlib import Path
from unittest.mock import MagicMock, patch

import geopandas as gpd

from lpc.io_vectors import fetch_overpass_power_lines, load_power_lines

SAMPLE_OVERPASS_RESPONSE = {
    "elements": [
        {"type": "node", "id": 1, "lat": 40.0, "lon": -105.0},
        {"type": "node", "id": 2, "lat": 40.0, "lon": -104.99},
        {"type": "node", "id": 3, "lat": 40.001, "lon": -104.99},
        {
            "type": "way",
            "id": 100,
            "nodes": [1, 2, 3],
            "tags": {"power": "line", "name": "Test Line", "voltage": "115000"},
        },
    ]
}


def test_fetch_overpass_power_lines_mocked() -> None:
    mock_resp = MagicMock()
    mock_resp.json.return_value = SAMPLE_OVERPASS_RESPONSE
    mock_resp.raise_for_status.return_value = None

    mock_session = MagicMock()
    mock_session.post.return_value = mock_resp

    geojson = fetch_overpass_power_lines(
        bbox=[39.99, -105.01, 40.01, -104.98],
        overpass_url="https://overpass.example/api/interpreter",
        session=mock_session,
        timeout_s=30,
    )

    assert geojson["type"] == "FeatureCollection"
    assert len(geojson["features"]) == 1
    feat = geojson["features"][0]
    assert feat["geometry"]["type"] == "LineString"
    assert feat["properties"]["power"] == "line"
    assert len(feat["geometry"]["coordinates"]) == 3

    # Verify the API was called once with the expected endpoint
    mock_session.post.assert_called_once()
    args, kwargs = mock_session.post.call_args
    assert args[0] == "https://overpass.example/api/interpreter"
    assert "data" in kwargs["data"]
    assert "power" in kwargs["data"]["data"]


def test_load_power_lines_uses_cache_when_file_exists(tmp_path: Path) -> None:
    # Pre-create a cache file
    cache = tmp_path / "power_lines.geojson"
    geojson = {
        "type": "FeatureCollection",
        "features": [
            {
                "type": "Feature",
                "properties": {"id": "cached"},
                "geometry": {"type": "LineString", "coordinates": [[-105.0, 40.0], [-104.99, 40.0]]},
            }
        ],
    }
    cache.write_text(json.dumps(geojson), encoding="utf-8")

    with patch("lpc.io_vectors.fetch_overpass_power_lines") as mock_fetch:
        gdf = load_power_lines(
            cache,
            source_crs="EPSG:4326",
            overpass_bbox=[39.9, -105.1, 40.1, -104.9],
        )
        mock_fetch.assert_not_called()

    assert isinstance(gdf, gpd.GeoDataFrame)
    assert len(gdf) == 1


def test_load_power_lines_fetches_and_caches_when_missing(tmp_path: Path) -> None:
    cache = tmp_path / "cache" / "power_lines.geojson"
    assert not cache.exists()

    fake_geojson = {
        "type": "FeatureCollection",
        "name": "power_lines_overpass",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": [
            {
                "type": "Feature",
                "properties": {"osm_id": 1, "power": "line"},
                "geometry": {"type": "LineString", "coordinates": [[-105.0, 40.0], [-104.99, 40.0]]},
            }
        ],
    }

    with patch("lpc.io_vectors.fetch_overpass_power_lines", return_value=fake_geojson) as mock_fetch:
        gdf = load_power_lines(
            cache,
            source_crs="EPSG:4326",
            overpass_bbox=[39.9, -105.1, 40.1, -104.9],
            overpass_url="https://overpass.example/api/interpreter",
        )
        mock_fetch.assert_called_once()

    # Cached file was created
    assert cache.exists()
    saved = json.loads(cache.read_text(encoding="utf-8"))
    assert saved["type"] == "FeatureCollection"
    assert len(gdf) == 1
