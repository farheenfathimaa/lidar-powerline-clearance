"""Power-line vector loading and Overpass fetching/caching."""

from __future__ import annotations

import json
import logging
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

import geopandas as gpd
import requests
from shapely.geometry import LineString

from lpc.crs import crs_from_user_string
from lpc.validate import validate_and_repair_powerlines

logger = logging.getLogger(__name__)

OVERPASS_URL = "https://overpass-api.de/api/interpreter"
DEFAULT_USER_AGENT = "lidar-powerline-clearance/0.1 (screening CLI)"
RETRYABLE_STATUS_CODES = {429, 500, 502, 503, 504}


def load_power_lines(
    path: str | Path,
    *,
    source_crs: str | None = "EPSG:4326",
    overpass_bbox: list[float] | None = None,
    overpass_url: str = OVERPASS_URL,
    include_minor_lines: bool = False,
    timeout_s: int = 60,
    retries: int = 1,
    backoff_s: float = 3.0,
) -> gpd.GeoDataFrame:
    """Load power lines from a local GeoJSON, or fetch from Overpass if needed.

    Behavior:
    - If ``path`` exists, it is loaded (no network call).
    - Else if ``overpass_bbox`` is provided, Overpass is queried once (with
      User-Agent, timeout, and retry with backoff) and cached to ``path``.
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
            overpass_bbox,
            overpass_url=overpass_url,
            include_minor_lines=include_minor_lines,
            timeout_s=timeout_s,
            retries=retries,
            backoff_s=backoff_s,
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
    include_minor_lines: bool = False,
    timeout_s: int = 60,
    retries: int = 1,
    backoff_s: float = 3.0,
    session: requests.Session | None = None,
    sleep_fn: Callable[[float], None] = time.sleep,
) -> dict[str, Any]:
    """Fetch ``power=line`` (and optionally ``power=minor_line``) from Overpass API.

    Parameters
    ----------
    bbox:
        ``[south, west, north, east]`` in WGS84 decimal degrees.
    """
    south, west, north, east = bbox
    minor_block = ""
    if include_minor_lines:
        minor_block = (
            f'\n  way["power"="minor_line"]({south},{west},{north},{east});'
            f'\n  relation["power"="minor_line"]({south},{west},{north},{east});'
        )
    query = f"""
[out:json][timeout:{int(timeout_s)}];
(
  way["power"="line"]({south},{west},{north},{east});
  relation["power"="line"]({south},{west},{north},{east});{minor_block}
);
out body;
>;
out skel qt;
""".strip()

    logger.info("Overpass query bbox (S,W,N,E): %s (minor_lines=%s)", bbox, include_minor_lines)
    http = session or requests.Session()
    last_exc: Exception | None = None
    attempts = 1 + max(0, int(retries))

    for attempt in range(attempts):
        try:
            resp = http.post(
                overpass_url,
                data={"data": query},
                headers={"User-Agent": DEFAULT_USER_AGENT},
                timeout=timeout_s,
            )
            status = getattr(resp, "status_code", 200)
            if isinstance(status, int) and status in RETRYABLE_STATUS_CODES:
                raise requests.HTTPError(
                    f"Overpass returned retryable HTTP {status}", response=resp
                )
            resp.raise_for_status()
            try:
                data = resp.json()
            except ValueError as exc:
                snippet = (getattr(resp, "text", "") or "")[:200].replace("\n", " ")
                raise RuntimeError(f"Overpass returned non-JSON response: {snippet!r}") from exc
            break
        except (requests.RequestException, RuntimeError) as exc:
            last_exc = exc
            if attempt + 1 >= attempts:
                raise RuntimeError(
                    f"Overpass API request failed after {attempts} attempt(s): {exc}"
                ) from exc
            delay = float(backoff_s) * (2**attempt)
            logger.warning(
                "Overpass attempt %d/%d failed (%s); retrying in %.1fs...",
                attempt + 1,
                attempts,
                exc,
                delay,
            )
            if delay > 0:
                sleep_fn(delay)
    else:  # pragma: no cover
        assert last_exc is not None
        raise last_exc

    geojson = overpass_json_to_geojson(data, include_minor_lines=include_minor_lines)
    logger.info("Overpass returned %d power-line features.", len(geojson.get("features", [])))
    if not geojson["features"]:
        wanted = "power=line/minor_line" if include_minor_lines else "power=line"
        raise ValueError(
            f"Overpass returned no {wanted} features for the given bounding box. "
            "Try a different bbox or provide a local GeoJSON."
        )
    return geojson


def overpass_json_to_geojson(
    data: dict[str, Any],
    *,
    include_minor_lines: bool = False,
) -> dict[str, Any]:
    """Convert an Overpass JSON response into a GeoJSON FeatureCollection.

    Only way geometries with >=2 nodes are emitted as LineStrings. Relations are
    not fully resolved beyond member ways present in the response (sufficient for
    common power=line use).
    """
    allowed_power = {"line", "minor_line"} if include_minor_lines else {"line"}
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
        if tags.get("power") not in allowed_power:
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
