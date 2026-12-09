# lidar-powerline-clearance

`lidar-powerline-clearance` is a small, runnable Python CLI that screens open LiDAR point clouds for points that may be too close to overhead power-line conductors. It combines a LAS/LAZ point cloud with a power-line vector layer (local GeoJSON or OpenStreetMap Overpass), reprojects everything to a metric CRS, estimates a simple 3D conductor position, computes true 3D point-to-segment clearances, and writes flagged points, summary tables, a map, plots, and a Markdown report.

There are two clearly separate ways to use it:

- **Run A — offline synthetic demo:** 30 seconds, no network, deterministic planted encroachments.
- **Run B — real USGS 3DEP tile + OpenStreetMap lines:** a real public LiDAR tile near Portland, Oregon, with real OSM power lines.

This is a **screening/demo tool**. It is not an engineering-grade clearance model and its output is not field-verified.

## Problem: Why Clearance Checks Matter

Vegetation encroachment around power lines is a common wildfire, outage, and safety risk. Utilities and vegetation managers need to identify where trees or brush are growing into the clearance envelope around conductors so they can prioritize trimming and inspection. LiDAR is useful because it captures 3D structure (ground, vegetation, wires) over large areas; combining it with line locations makes it possible to screen for potential clearance issues before field visits.

## Architecture

```mermaid
flowchart TD
    A[Config YAML] --> B[Load & validate inputs]
    C[LAS/LAZ point cloud] --> B
    D[Power lines GeoJSON\nor Overpass bbox] --> B

    B --> E[Extract horizontal CRS / vertical units]
    E --> F[Reproject points + lines to metric CRS]

    F --> G[Select candidate points\nclass codes or HAG fallback]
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
2. **Handle CRS, compound WKT, and vertical units** — Extracts the horizontal metric CRS from a compound WKT (for example `NAD83(2011) / Conus Albers + NAVD88 height`), detects vertical units from the vertical CRS / LAS GeoKey / WKT, and converts Z to metres when needed. Distance is never measured in degrees.
3. **Select candidate points** — Uses LAS classification codes (default ASPRS 3/4/5 = low/medium/high vegetation). If the tile has no vegetation classes, it falls back to a simple height-above-ground (HAG) estimate using a grid-minimum ground surface. Known non-vegetation classes can be excluded from the fallback via `hag_exclude_class_codes`.
4. **Model conductor height (approximation)** — For each power-line span, the tool samples ground elevation under the line, then sets conductor Z as `ground + assumed_conductor_height_m - sag_m_at_midspan`. Each span is represented as two 3D sub-segments (start-mid, mid-end) to include the sag dip. This is a simple screening approximation, not a catenary model.
5. **Spatial index + 3D distance** — A SciPy `cKDTree` indexes candidate XY coordinates. For each conductor segment, only nearby candidates are queried. True 3D shortest distance is computed with a vectorized NumPy point-to-segment formula.
6. **Flag, cluster, rank** — Points closer than `clearance_limit_m` are flagged. Flagged points are grouped into spatial clusters per span (connected components within `cluster_distance_m`). Spans are ranked by minimum clearance, and the report breaks flagged points down by original LAS class code.
7. **Write outputs** — Produces GeoJSON/CSV for flagged points, a span summary CSV, an interactive Folium HTML map, a matplotlib profile/plan plot for the worst span, and a Markdown report with parameters, counts, quality findings, and limitations.

## Quick Start

### Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
# or
make install
```

## Run A: offline synthetic demo (30 seconds, no network)

The demo generates a tiny synthetic LAS + power-line GeoJSON, plants encroachments near mid-span, and runs the full pipeline offline. It is deterministic and safe to run anywhere.

```bash
python -m lpc demo --output output/demo
# or
make demo
```

Actual result from this run:

- Total points: **685**
- Vegetation points (ASPRS class 5): **260**
- Flagged points: **9**
- Flagged spans: **1**
- Minimum clearance: **0.301 m** (limit 6.0 m)
- CRS: `EPSG:32613 (WGS 84 / UTM zone 13N)`

```text
Demo complete.
  Output dir:        output/demo
  Total points:      685
  Vegetation points: 260
  Flagged points:    9
  Flagged spans:     1
  Min clearance (m): 0.301
  Target CRS:        EPSG:32613 (WGS 84 / UTM zone 13N)
```

Outputs: `report.md`, `flagged_points.geojson/csv`, `span_summary.csv`, `clearance_map.html`, `worst_span_profile.png`, plus the generated inputs under `synthetic_data/`.

### Output images

**Clearance map** — one power line with the nine flagged points. Red is the worst clearance; green is near the 6.0 m limit. The closest planted encroachments are near mid-span (~0.3–1.6 m clearance), and one green point near the east end is at ~5.98 m, just under the limit.

![Synthetic demo clearance map](docs/images/demo_clearance_map.png)

**Worst span** — plan and elevation profile for the single demo span, with the flagged points marked.

![Synthetic demo worst span](docs/images/demo_worst_span.png)

## Run B: real USGS 3DEP tile + OpenStreetMap lines

This is the genuine real-world run. It uses a public USGS 3DEP QL1 tile near Portland, Oregon, and OpenStreetMap power lines.

### Data

- Tile: `USGS Lidar Point Cloud OR_OLCMetro_2019_A19 w2057n2792`
- Source: USGS The National Map (TNM) Access API, dataset `Lidar Point Cloud (LPC)`
- Exact URL: <https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/OR_OLCMetro_2019_A19/OR_OLCMetro_2019/LAZ/USGS_LPC_OR_OLCMetro_2019_A19_w2057n2792.laz>
- Format: LAZ, LAS 1.4, point format 6, 48,390,460 bytes (46.1 MiB), 8,726,224 raw points
- Power lines: OpenStreetMap `power=line` / `power=minor_line` via Overpass, cached in `data/cache/`

The downloaded tile and cached lines are gitignored. The helper resolves the exact URL through the TNM API, prints it, and skips the download if `data/raw/` already contains the file:

```bash
python scripts/download_usgs_tile.py
```

### Run it

```bash
rm -rf output/usgs_run
make real-demo
# equivalent to:
#   python scripts/download_usgs_tile.py
#   python -m lpc run --config demo/usgs_run/config.yaml
```

If the OSM cache is missing, the first run fetches the lines from Overpass and caches them; later runs use the local file. Full reproduction details are in [docs/REAL_RUN.md](docs/REAL_RUN.md).

### Actual results

- Raw points: **8,726,224** → analysed after deterministic `max_points` thinning: **4,363,112** (stride 2)
- Density: **4.3633 pts/m²**
- Source CRS: `NAD83(2011) / Conus Albers + NAVD88 height - Geoid12B (m)` (compound WKT)
- Analysis CRS: **EPSG:6350 (NAD83(2011) / Conus Albers)**
- Vertical units: **metres** (NAVD88 Geoid12B, EPSG:5703; scale factor 1.0)
- Vegetation selection: **height-above-ground fallback** (tile has no ASPRS classes 3/4/5)
- Candidate points (HAG): **1,629,770**
- Spans evaluated: **61**
- Points evaluated near conductors: **468,492**
- Flagged points: **17,009**
- Flagged spans: **54**
- Minimum clearance: **0.0142 m** (limit 6.0 m)
- Pipeline runtime: **14.50 s**
- Peak RSS: **898.6 MB**

```text
Clearance analysis complete.
  Total points:      4363112
  Density (pts/m^2): 4.3633
  Vegetation points: 1629770 (height_above_ground)
  Spans evaluated:   61
  Evaluated points:  468492
  Flagged points:    17009
  Flagged spans:     54
  Min clearance (m): 0.0142
  Target CRS:        EPSG:6350 (NAD83(2011) / Conus Albers)
  Vertical units:    meters
  Runtime (s):       14.5
  Peak RSS (MB):     898.6
```

> **Important limitation — unclassified tile:** This tile has **no ASPRS vegetation classes** (3/4/5). The height-above-ground fallback therefore treats any non-ground point above the minimum height as a candidate, including buildings, poles, vehicles and bridge structures. The report says **flagged points**, not “vegetation points”, for that reason. In this run **all 17,009 flagged points are LAS class 1 (Unclassified)**; the fallback excluded 276,159 points in the configured non-vegetation classes (2, 6, 7, 9, 10, 11, 13, 14, 15, 16, 17, 18), but class 1 can still contain non-vegetation objects. Review before acting.

### Output images

**Clearance map** — 2,000 of the 17,009 flagged points (the HTML map is subsampled for responsiveness) along the OpenStreetMap power lines near Portland, Oregon. Red is the worst clearance; green is near the 6.0 m limit.

![USGS clearance map](docs/images/usgs_clearance_map.png)

**Worst span** — plan and elevation profile for the span with the lowest clearance (0.014 m).

![USGS worst span](docs/images/usgs_worst_span.png)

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
| `overpass_include_minor_lines` | bool | `false` | Also fetch `power=minor_line` from Overpass. |
| `overpass_timeout_s` | int | `60` | Overpass query and HTTP timeout (seconds). |
| `overpass_retries` | int | `1` | Retries for transient Overpass failures (HTTP 429/5xx, request errors, non-JSON). |
| `clearance_limit_m` | float | `6.0` | Minimum allowed 3D clearance in metres. Points closer than this are flagged. |
| `assumed_conductor_height_m` | float | `12.0` | Assumed conductor attachment height above ground (m). Approximation. |
| `sag_m` | float | `1.0` | Constant mid-span sag (m) subtracted from conductor height at mid-span. |
| `vegetation_class_codes` | list[int] | `[3,4,5]` | LAS classification codes treated as vegetation. |
| `hag_exclude_class_codes` | list[int] | `[2,6,7,9,10,11,13,14,15,16,17,18]` | Classes excluded from the HAG fallback when classification is present. |
| `unclassified_veg_height_min_m` | float | `2.0` | HAG fallback minimum (m) when vegetation classes are unavailable. |
| `unclassified_veg_height_max_m` | float | `60.0` | HAG fallback maximum (m). |
| `ground_sample_cell_m` | float | `25.0` | Cell size for simple ground estimation in HAG fallback. |
| `target_crs` | string or null | `null` | Target projected metric CRS (e.g. `EPSG:32613`). If null, derived from the data. |
| `source_point_cloud_crs` | string or null | `null` | Override point cloud CRS when the LAS header lacks one. |
| `source_power_lines_crs` | string | `EPSG:4326` | CRS for the power-line layer (used/overridden as configured). |
| `vertical_units` | string | `auto` | `auto`, `meters`, `feet`, or `us_survey_feet`. |
| `bbox` | `[S,W,N,E]` or null | `null` | Optional WGS84 crop applied to the point cloud before analysis. |
| `max_points` | int or null | `5000000` | Deterministic stride-thinning cap before analysis. Set null for all points. |
| `candidate_radius_m` | float | `25.0` | Radius around segments to select candidate points. |
| `cluster_distance_m` | float | `3.0` | Distance threshold for clustering flagged points per span. |

## Outputs

| File | Description |
|---|---|
| `flagged_points.geojson` | Flagged points (WGS84 GeoJSON) with distance/deficit/class attributes. |
| `flagged_points.csv` | Same flagged points as CSV. |
| `span_summary.csv` | Per-span summary ranked by minimum clearance. |
| `clearance_map.html` | Interactive Folium map (power lines + flagged points colored by clearance). |
| `worst_span_profile.png` | Matplotlib profile/plan plot for the worst span. |
| `report.md` | Run report: counts, per-class breakdown, parameters, data-quality findings, limitations. |

## Testing

```bash
make test
# or
python -m pytest --cov=lpc --cov-report=term-missing --cov-fail-under=80
```

The tests cover:

- 3D point-to-segment distance (known-answer cases)
- CRS reprojection, UTM estimation, compound WKT extraction, and vertical-unit detection
- Validation (swapped lon/lat detection, invalid geometry repair, tile clipping)
- LAS/LAZ loading with compound CRS, feet conversion, bbox crop and `max_points` thinning
- Demo end-to-end run (locks the documented 685/260/9/1/0.301 numbers)
- Report fallback warning and flagged-point-by-class breakdown
- Overpass fetch behavior (mocked; no network), including retries/backoff

## Docker

Build and run the offline demo in Docker:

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
make demo          # Run A: offline synthetic demo
make real-demo     # Run B: download/skip USGS tile, then run real config
make test          # pytest with coverage (>=80%)
make lint          # ruff lint
make docker-build  # build Docker image
make docker-demo   # run demo in docker compose
```

## Limitations (Honest)

- **No conductor heights in OSM/GeoJSON.** Real conductor heights are usually unknown in open vector data. This tool assumes `ground + assumed_conductor_height_m - sag`.
- **Constant sag model.** Sag is a fixed mid-span dip, not a temperature/tension/loading-dependent catenary.
- **OSM lines have no heights** and may be incomplete, outdated, or simplified. Conductor height and sag are assumptions.
- **Unclassified LiDAR.** When ASPRS classes 3/4/5 are absent, the HAG fallback treats any non-ground point above the minimum height as a candidate. That can include buildings, poles, vehicles, bridges and other structures, so the report calls them **flagged points**, not vegetation. This applies to the real USGS run above.
- **Not field-verified.** Results are screening candidates for prioritization, not a survey, legal clearance determination, or utility design model.
- **Vertical datum.** Point cloud Z is used as provided (after unit conversion); no geoid/vertical datum transformation is performed.
- **Performance.** The implementation is vectorized and uses spatial indexing, but very large tiles still require memory/time; `max_points` is a deterministic screening guard, not a substitute for tiling.
- **No wire detection.** The tool does not detect conductors from LiDAR; it uses the provided vector line location.

## What I would do next

- Classify or segment vegetation properly on unclassified tiles (PDAL/CSF ground + vegetation, or an ML point-cloud classifier) instead of relying on HAG.
- Detect conductors/wires from LiDAR where returns exist, and use structure/attachment metadata for conductor height.
- Replace the constant sag with a catenary model parameterized by tension/temperature/loading.
- Add per-span asset metadata (voltage, structure height, conductor type) from utility GIS.
- Add chunked/tiled processing for full-project LAZ and COG workflows instead of a global point cap.
- Add field-photo/work-order export and a review UI for flagged spans.
- Validate a subset of flagged spans in the field and report precision/recall.

## Data Sources & Licences

- **USGS 3DEP LiDAR** — Public domain (U.S. Government work). See USGS/3DEP program pages for citation guidance. <https://www.usgs.gov/3d-elevation-program>
- **OpenStreetMap data** — © OpenStreetMap contributors, available under the Open Database License (ODbL). <https://www.openstreetmap.org/copyright>
- **Overpass API** — A public OSM query service; use responsibly and cache results (this tool caches locally).

Do not commit downloaded LAS/LAZ tiles, cache files, or large derived outputs to git.

## Project Layout

```text
.
├── src/lpc/              # package (CLI, pipeline, IO, geometry, viz, reporting)
├── tests/                # pytest tests
├── scripts/              # helper scripts (USGS TNM tile download)
├── data/
│   ├── README.md         # where to get data
│   └── sample/           # tiny sample GeoJSON
├── demo/
│   └── usgs_run/         # Run B: real USGS tile + OSM config
├── docs/
│   ├── EXPLAINED.md      # plain-English module walkthrough
│   ├── REAL_RUN.md       # exact real-run reproduction and results
│   ├── SCREENSHOTS.md    # how to refresh the README images
│   └── images/           # generated screenshots
├── config.yaml           # example config
├── Dockerfile
├── docker-compose.yml
├── Makefile
└── .github/workflows/ci.yml
```

## License

MIT — see [LICENSE](LICENSE).
