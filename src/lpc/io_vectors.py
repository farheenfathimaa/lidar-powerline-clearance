"""Power-line vector loading and Overpass fetching/caching."""

from __future__ import annotations

import json
import logging
from pathlib import Path
from typing import Any

import geopandas as gpd
import requests
from shapely.geometry import LineString

from lpc.crs import crs_from_user_string
from lpc.validate import validate_and_repair_powerlines

logger = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
DEFAULT_USER_AGENT = "lidar-powerline-clearance/0.1 (educational demo)"


def load_power_lines(
    path: str | Path,
    *,
    source_crs: str | None = "EPSG:4326",
    overpass_bbox: list[float] | None = None,
    overpass_url: str = OVERPASS_URL,
    timeout_s: int = 60,
) -> gpd.GeoDataFrame:
    """Load power lines from a local GeoJSON, or fetch from Overpass if needed.

    Behavior:
    - If ``path`` exists, it is loaded (no network call).
    - Else if ``overpass_bbox`` is provided, Overpass is queried once and the
      result is saved to ``path`` (cache) before loading.
    - Else an error is raised.
    """
    path = Path(path)
    src_crs = crs_from_user_string(source_crs)

    if path.exists():
        logger.info("Loading power lines from local file: %s", path)
        gdf = gpd.read_file(path)
    elif overpass_bbox is not None:
        logger.info("Power-line file not found locally; fetching from Overpass API (once).")
        geojson = fetch_overpass_power_lines(
            overpass_bbox, overpass_url=overpass_url, timeout_s=timeout_s
        )
        save_geojson(geojson, path)
        gdf = gpd.GeoDataFrame.from_features(geojson["features"], crs="EPSG:4326")
    else:
        raise FileNotFoundError(
            f"Power-line file not found: {path}. "
            "Provide an existing GeoJSON path or set overpass_bounding_box in config."
        )

    gdf = validate_and_repair_powerlines(gdf, source_crs=src_crs)
    return gdf


def fetch_overpass_power_lines(
    bbox: list[float],
    *,
    overpass_url: str = OVERPASS_URL,
    timeout_s: int = 60,
    session: requests.Session | None = None,
) -> dict[str, Any]:
    """Fetch ``power=line`` features from the Overpass API for a WGS84 bbox.

    Parameters
    ----------
    bbox:
        ``[south, west, north, east]`` in WGS84 decimal degrees.
    """
    south, west, north, east = bbox
    query = f"""
[out:json][timeout:{int(timeout_s)}];
(
  way["power"="line"]({south},{west},{north},{east});
  relation["power"="line"]({south},{west},{north},{east});
);
out body;
>;
out skel qt;
""".strip()

    logger.info("Overpass query bbox (S,W,N,E): %s", bbox)
    http = session or requests.Session()
    resp = http.post(
        overpass_url,
        data={"data": query},
        headers={"User-Agent": DEFAULT_USER_AGENT},
        timeout=timeout_s,
    )
    resp.raise_for_status()
    data = resp.json()
    geojson = overpass_json_to_geojson(data)
    logger.info("Overpass returned %d power-line features.", len(geojson.get("features", [])))
    if not geojson["features"]:
        raise ValueError(
            "Overpass returned no power=line features for the given bounding box. "
            "Try a different bbox or provide a local GeoJSON."
        )
    return geojson


def overpass_json_to_geojson(data: dict[str, Any]) -> dict[str, Any]:
    """Convert an Overpass JSON response into a GeoJSON FeatureCollection.

    Only way geometries with >=2 nodes are emitted as LineStrings. Relations are
    not fully resolved beyond member ways present in the response (sufficient for
    common power=line use).
    """
    elements = data.get("elements", [])
    nodes: dict[int, tuple[float, float]] = {}
    ways: list[dict[str, Any]] = []

    for el in elements:
        etype = el.get("type")
        if etype == "node":
            nid = el.get("id")
            lat = el.get("lat")
            lon = el.get("lon")
            if nid is not None and lat is not None and lon is not None:
                nodes[int(nid)] = (float(lon), float(lat))
        elif etype == "way":
            ways.append(el)

    features: list[dict[str, Any]] = []
    for way in ways:
        tags = way.get("tags", {}) or {}
        if tags.get("power") != "line":
            # May be an untagged member way; include only if it has no power tag? skip.
            continue
        coords: list[tuple[float, float]] = []
        for nid in way.get("nodes", []):
            pt = nodes.get(int(nid))
            if pt is not None:
                coords.append(pt)
        if len(coords) < 2:
            continue
        geom = LineString(coords)
        if not geom.is_valid or geom.is_empty:
            continue
        props = {
            "osm_id": way.get("id"),
            "power": tags.get("power"),
            "name": tags.get("name"),
            "voltage": tags.get("voltage"),
            "operator": tags.get("operator"),
        }
        features.append({"type": "Feature", "properties": props, "geometry": geom.__geo_interface__})

    return {
        "type": "FeatureCollection",
        "name": "power_lines_overpass",
        "crs": {"type": "name", "properties": {"name": "urn:ogc:def:crs:OGC:1.3:CRS84"}},
        "features": features,
    }


def save_geojson(geojson: dict[str, Any], path: Path) -> None:
    """Save a GeoJSON dict to disk, creating parent directories."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("w", encoding="utf-8") as fh:
        json.dump(geojson, fh, indent=2)
    logger.info("Saved GeoJSON cache: %s", path)
