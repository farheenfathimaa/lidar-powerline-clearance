# Data directory

This folder holds **local-only** data. Large/raw datasets are gitignored and must not be committed.

## What you need

1. **LiDAR point cloud (LAS/LAZ)** — a USGS 3DEP tile or any LAS/LAZ file with a CRS.
2. **Power-line vector layer** — a GeoJSON LineString/MultiLineString file, or let the tool fetch
   `power=line` features from the OpenStreetMap Overpass API for a bounding box.

## Getting a USGS 3DEP tile (real data)

1. Open the USGS National Map downloader: https://apps.nationalmap.gov/downloader/
2. Zoom to your area of interest (pick an area that has power lines).
3. Under "Elevation Products (3DEP)", select **Lidar Point Cloud (LPC)** and choose a recent
   LAZ tile. Add it to cart and download.
4. Place the `.laz` file under `data/raw/` (this folder is gitignored).

You can also browse 3DEP on AWS (no account needed): https://registry.opendata.aws/usgs-lidar/
and use the USGS/Entwine viewer to pick a resource.

## Getting a power-line layer (real data)

### Option A — Overpass API (automatic)
Set `overpass_bounding_box: [south, west, north, east]` in your config (WGS84 lat/lon) and
set `power_lines` to a cache path like `data/cache/power_lines.geojson`. The pipeline will
fetch `power=line` features once and save them locally. Example bbox (Fort Collins, CO area):

```yaml
power_lines: "data/cache/power_lines.geojson"
overpass_bounding_box: [40.70, -105.10, 40.76, -105.02]
```

### Option B — Your own GeoJSON
Export power lines as GeoJSON (EPSG:4326) from QGIS, OSM, or your utility GIS and point
`power_lines` at the file.

## Sample data

`data/sample/sample_powerline.geojson` is a tiny synthetic power-line feature used by tests/docs.
It is intentionally small and safe to commit.
