# lidar-powerline-clearance

`lidar-powerline-clearance` is a small, runnable Python CLI that screens open LiDAR point clouds for vegetation points that may be too close to overhead power-line conductors. It combines a LAS/LAZ point cloud with a power-line vector layer (local GeoJSON or OpenStreetMap Overpass), reprojects everything to a metric CRS, estimates a simple 3D conductor position, computes true 3D point-to-segment clearances, and writes flagged points, summary tables, a map, plots, and a Markdown report.

## Problem: Why Clearance Checks Matter

Vegetation encroachment around power lines is a common wildfire, outage, and safety risk. Utilities and vegetation managers need to identify where trees or brush are growing into the clearance envelope around conductors so they can prioritize trimming and inspection. LiDAR is useful because it captures 3D structure (ground, vegetation, wires) over large areas; combining it with line locations makes it possible to screen for potential clearance issues before field visits.

This project is a **screening/demo tool**. It is not an engineering-grade clearance model.

## Architecture

```mermaid
flowchart TD
    A[Config YAML] --> B[Load & validate inputs]
    C[LAS/LAZ point cloud] --> B
    D[Power lines GeoJSON\nor Overpass bbox] --> B

    B --> E[Estimate UTM / metric CRS]
    E --> F[Reproject points + lines to metric CRS]

    F --> G[Select vegetation points\nclass codes or HAG fallback]
    F --> H[Build 3D conductor segments\nground + height - sag]

    G --> I[Spatial index cKDTree\ncandidate points near spans]
    H --> I
    I --> J[Vectorized 3D point-to-segment distance]

    J --> K[Flag points below clearance limit]
    K --> L[Cluster flagged points per span\nrank spans by min clearance]

    L --> M[flagged_points.geojson / csv]
    L --> N[span_summary.csv]
    L --> O[clearance_map.html - Folium]
    L --> P[worst_span_profile.png - Matplotlib]
    L --> Q[report.md]
```

## How It Works (Step by Step)

1. **Load & validate inputs** — Checks that files exist, the point cloud has a CRS, coordinates look sane, and power-line geometries are valid. Invalid geometries are repaired with `shapely.make_valid()` and logged. Empty geometries are dropped. A lat/lon swap check catches common x/y mistakes. Point count and density are reported.
2. **Reproject to metric CRS** — All data is reprojected to a projected CRS in meters. If you don't set `target_crs`, the tool estimates a local UTM zone from the data center. Distance is never measured in degrees.
3. **Select vegetation points** — Uses LAS classification codes (default ASPRS 3/4/5 = low/medium/high vegetation). If the tile is unclassified (or missing classes), it falls back to a simple height-above-ground (HAG) estimate using a grid-minimum ground surface and logs the fallback.
4. **Model conductor height (approximation)** — For each power-line segment, the tool samples ground elevation under the line (nearest ground-class points, or a thinned point sample), then sets conductor Z as `ground + assumed_conductor_height_m - sag_m_at_midspan`. Each span is represented as two 3D sub-segments (start-mid, mid-end) to include the sag dip. This is a simple screening approximation, not a catenary model.
5. **Spatial index + 3D distance** — A SciPy `cKDTree` indexes vegetation XY coordinates. For each conductor segment, only nearby candidate points are queried. True 3D shortest distance is computed with a vectorized NumPy point-to-segment formula.
6. **Flag, cluster, rank** — Points closer than `clearance_limit_m` are flagged. Flagged points are grouped into spatial clusters per span (connected components within `cluster_distance_m`). Spans are ranked by minimum clearance.
7. **Write outputs** — Produces GeoJSON/CSV for flagged points, a span summary CSV, an interactive Folium HTML map, a matplotlib profile/plan plot for the worst span, and a Markdown report with parameters, counts, quality findings, and limitations.

## Quick Start

### 1) Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
```

Or with Make:

```bash
make install
```

### 2) Run the offline demo (recommended first)

The demo generates a tiny synthetic LAS + power line, runs the full pipeline, and writes outputs to `output/demo/`.

```bash
python -m lpc demo --output output/demo
# or
make demo
```

Expected outputs include:

- `output/demo/report.md`
- `output/demo/flagged_points.geojson`
- `output/demo/flagged_points.csv`
- `output/demo/span_summary.csv`
- `output/demo/clearance_map.html`
- `output/demo/worst_span_profile.png`

### 3) Run on real data

#### Get a LiDAR tile (USGS 3DEP)

1. Open the USGS National Map Downloader: https://apps.nationalmap.gov/downloader/
2. Zoom to an area with overhead power lines.
3. Select **Elevation Products (3DEP)** → **Lidar Point Cloud (LPC)**.
4. Download a LAZ tile and place it at `data/raw/your_tile.laz`.

(You can also browse AWS Open Data USGS LiDAR: https://registry.opendata.aws/usgs-lidar/)

#### Get power lines (OpenStreetMap Overpass)

Pick a WGS84 bounding box as `[south, west, north, east]` that overlaps your tile. The pipeline will fetch `power=line` features **once** and cache them locally.

Example config (`config.yaml`):

```yaml
point_cloud: "data/raw/your_tile.laz"
power_lines: "data/cache/power_lines.geojson"
overpass_bounding_box: [40.70, -105.10, 40.76, -105.02]  # [S, W, N, E]
output_dir: "output/run1"
clearance_limit_m: 6.0
assumed_conductor_height_m: 12.0
sag_m: 1.0
vegetation_class_codes: [3, 4, 5]
target_crs: null
source_power_lines_crs: "EPSG:4326"
```

Run:

```bash
python -m lpc run --config config.yaml
```

To use your own power-line GeoJSON instead of Overpass, set `power_lines` to that file and leave `overpass_bounding_box: null`.

## CLI

```bash
python -m lpc --help
python -m lpc run --config config.yaml
python -m lpc demo --output output/demo
```

## Config Reference

| Key | Type | Default | Description |
|---|---|---:|---|
| `point_cloud` | string (path) | required | LAS/LAZ point cloud path. |
| `power_lines` | string (path) | required | Power-line GeoJSON path (input or cache destination). |
| `output_dir` | string (path) | `output` | Directory for outputs. |
| `overpass_bounding_box` | `[S,W,N,E]` or null | `null` | WGS84 bbox for Overpass `power=line` fetch. Used only when `power_lines` does not exist. |
| `clearance_limit_m` | float | `6.0` | Minimum allowed 3D clearance in meters. Points closer than this are flagged. |
| `assumed_conductor_height_m` | float | `12.0` | Assumed conductor attachment height above ground (m). Approximation. |
| `sag_m` | float | `1.0` | Constant mid-span sag (m) subtracted from conductor height at mid-span. |
| `vegetation_class_codes` | list[int] | `[3,4,5]` | LAS classification codes treated as vegetation. |
| `unclassified_veg_height_min_m` | float | `2.0` | HAG fallback minimum (m) when classification is unavailable. |
| `unclassified_veg_height_max_m` | float | `60.0` | HAG fallback maximum (m). |
| `ground_sample_cell_m` | float | `25.0` | Cell size for simple ground estimation in HAG fallback. |
| `target_crs` | string or null | `null` | Target projected metric CRS (e.g. `EPSG:32613`). If null, estimated from data. |
| `source_point_cloud_crs` | string or null | `null` | Override point cloud CRS when LAS header lacks one. |
| `source_power_lines_crs` | string | `EPSG:4326` | CRS for the power-line layer (used/overridden as configured). |
| `candidate_radius_m` | float | `25.0` | Radius around segments to select candidate vegetation points. |
| `cluster_distance_m` | float | `3.0` | Distance threshold for clustering flagged points per span. |

## Outputs

| File | Description |
|---|---|
| `flagged_points.geojson` | Flagged vegetation points (WGS84 GeoJSON) with distance/deficit attributes. |
| `flagged_points.csv` | Same flagged points as CSV. |
| `span_summary.csv` | Per-span summary ranked by minimum clearance. |
| `clearance_map.html` | Interactive Folium map (power lines + flagged points colored by clearance). |
| `worst_span_profile.png` | Matplotlib profile/plan plot for the worst span. |
| `report.md` | Run report: counts, parameters, data-quality findings, limitations. |

## Sample Outputs (from actual runs)

### Synthetic demo (`python -m lpc demo --output output/demo`)

- Total points: 685 | Vegetation points: 260 | Flagged: **9** | Flagged spans: 1 | Min clearance: **0.301 m**
- Outputs: `output/demo/report.md`, `flagged_points.geojson/csv`, `span_summary.csv`, `clearance_map.html`, `worst_span_profile.png`

![Synthetic demo worst span](docs/images/demo_worst_span.png)

**Map note:** the synthetic demo shows one power line with a cluster of red/orange points near mid-span (planted encroachments, ~0.3–1.6 m clearance) and one green point near the east end (~5.98 m, just under the 6.0 m limit). Red = worst clearance, green = near limit.

### Real LiDAR demo (`python -m lpc run --config demo/real_data/config_real.yaml`)

- Real dataset: `demo/real_data/real_sample.laz` (public laspy sample LAS, downloaded from the internet; 1065 points, classes 1/2, no embedded CRS)
- Power line: local demo overlay (`demo/real_data/powerline_overlay.geojson`) in the same coordinate space
- Pipeline behavior exercised: missing-CRS override, HAG vegetation fallback, metric distance calculation, reporting
- Result: Total 1065 | Vegetation (HAG fallback) 327 | Evaluated 71 | Flagged **1** | Min clearance **9.647 m** (limit 15.0 m)

![Real data worst span](docs/images/real_worst_span.png)

**Map note:** the real-data demo shows one line and one flagged point (green/near-limit) because only 1 point fell below the 15 m limit in this sparse sample. The real sample has no embedded CRS/georeference, so the HTML map basemap location is not meaningful; the distance math and pipeline outputs are still correct in the assumed metric CRS. For a fully georeferenced real-world run (real basemap alignment + real OSM lines), use a USGS 3DEP LAZ with embedded CRS and an Overpass bbox as described below.

## Testing

```bash
make test
# or
python -m pytest --cov=lpc --cov-report=term-missing --cov-fail-under=80
```

The tests cover:

- 3D point-to-segment distance (known-answer cases)
- CRS reprojection round trip and UTM estimation
- Validation (swapped lon/lat detection, invalid geometry repair)
- Demo end-to-end run (flags planted points)
- Overpass fetch behavior (mocked; no network)

## Docker

Build and run the demo in Docker:

```bash
make docker-build
make docker-demo
# or
docker build -t lidar-powerline-clearance:latest .
docker compose run --rm demo
```

The demo writes outputs to `./output/demo` via the mounted volume.

## Make Targets

```bash
make install       # install package + dev deps
make demo          # run offline synthetic demo
make test          # pytest with coverage (>=80%)
make lint          # ruff lint
make docker-build  # build Docker image
make docker-demo   # run demo in docker compose
```

## Limitations (Honest)

- **No conductor heights in OSM/GeoJSON** — Real conductor heights are usually unknown in open vector data. This tool assumes `ground + assumed_conductor_height_m - sag`.
- **Constant sag model** — Sag is a fixed mid-span dip, not a temperature/tension/loading-dependent catenary.
- **Not engineering-grade** — This is a screening tool for demos and prioritization, not a survey, legal clearance determination, or utility design model.
- **Vertical datum** — Point cloud Z values are used as-is; no vertical datum transformation is performed.
- **Unclassified LiDAR** — If classification is missing, the HAG fallback is a simple heuristic and may misclassify objects.
- **Performance** — The implementation is vectorized and uses spatial indexing, but very large tiles may still require significant memory/time.
- **OSM completeness** — Overpass/OSM power-line data may be missing, outdated, or simplified.
- **No wire detection** — The tool does not detect conductors from LiDAR; it uses the provided vector line location.

## Future Work

- Conductor extraction from LiDAR (wire classification) instead of assumed heights.
- Proper catenary model with span tension/temperature parameters.
- Terrain-following DEM / ground classification (PDAL/CSF) for unclassified tiles.
- Per-span conductor metadata (voltage, structure height) when available.
- Tiling/chunked processing for very large LAZ/COG workflows.
- Web UI / map dashboard for reviewing flagged spans.
- Integration with utility asset systems and work-order export.

## Data Sources & Licences

- **USGS 3DEP LiDAR** — Public domain (U.S. Government work). See USGS/3DEP program pages for citation guidance. https://www.usgs.gov/3d-elevation-program
- **OpenStreetMap data** — © OpenStreetMap contributors, available under the Open Database License (ODbL). https://www.openstreetmap.org/copyright
- **Overpass API** — A public OSM query service; use responsibly and cache results (this tool caches locally).

Do not commit downloaded LAS/LAZ tiles or large derived outputs to git.

## Project Layout

```
.
├── src/lpc/              # package (CLI, pipeline, IO, geometry, viz, reporting)
├── tests/                # pytest tests
├── data/
│   ├── README.md         # where to get data
│   └── sample/           # tiny sample GeoJSON
├── docs/EXPLAINED.md     # plain-English module walkthrough
├── config.yaml           # example config
├── Dockerfile
├── docker-compose.yml
├── Makefile
└── .github/workflows/ci.yml
```

## License

MIT — see [LICENSE](LICENSE).
