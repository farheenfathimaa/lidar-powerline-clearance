# EXPLAINED.md — Module-by-module walkthrough

This document explains the project in plain English. The goal is that you can open any file and explain what it does, why it exists, and which function matters most.

## Big picture

The program answers one question: **"Which vegetation points in this LiDAR cloud are too close to a power line?"**

It does that by loading LiDAR points and power-line vectors, putting them in the same metric coordinate system, estimating a simple 3D conductor position, measuring 3D distance from vegetation points to the conductor, and reporting the points that violate a clearance limit.

---

## `src/lpc/__init__.py`
**What it does:** Package marker and version string (`__version__`).
**Why:** Lets Python treat `lpc` as a package and gives tests/CLI a single version source.
**Key thing:** `__version__ = "0.1.0"`.

## `src/lpc/__main__.py`
**What it does:** Makes `python -m lpc` work.
**Why:** A clean CLI entry point without needing an installed console script.
**Key function:** It imports `app` from `cli.py` and calls `app()`.

## `src/lpc/cli.py`
**What it does:** Defines the command-line interface using Typer.
**Why:** Users need simple commands to run the pipeline and the demo.
**Key functions:**
- `run(config=...)` — loads YAML config and runs the real pipeline.
- `demo(output=...)` — generates synthetic data and runs the full pipeline offline.
- `_setup_logging()` — configures logging (the project uses logging, not print).

## `src/lpc/config.py`
**What it does:** Loads and validates the YAML config into a typed `Config` dataclass.
**Why:** Centralizes all tunable parameters and catches bad values early (bad bbox, negative clearance, sag >= height, etc.).
**Key functions:**
- `load_config(path)` — reads YAML, resolves relative paths against the config file location, normalizes types, and validates.
- `validate_config(cfg)` — enforces numeric/logic constraints.

## `src/lpc/crs.py`
**What it does:** Handles coordinate reference systems (CRS), compound-WKT unwrapping, vertical units, and reprojection.
**Why:** Distance in degrees is meaningless. The pipeline must measure meters, so everything is converted to a projected metric CRS.
**Key functions:**
- `extract_horizontal_crs(crs)` — unwraps a compound CRS (e.g. Albers + NAVD88) to its horizontal component.
- `detect_vertical_units(crs, raw_wkt=..., geokey_vertical_unit=...)` — finds metres/feet/US-survey-feet from the vertical CRS, LAS GeoKey, or WKT.
- `estimate_utm_crs(lon, lat)` — picks a UTM zone from a lon/lat sample.
- `choose_target_crs(...)` — uses explicit config CRS if given, else a projected data CRS, else estimates UTM.
- `ensure_projected_metric(crs)` — refuses geographic/degree CRSs for distance calculations.
- `reproject_points(...)` / `reproject_gdf(...)` — reproject numpy point arrays and GeoDataFrames.

## `src/lpc/validate.py`
**What it does:** Input validation and geometry repair.
**Why:** Real-world GIS/LiDAR inputs are messy: missing CRS, swapped lat/lon, empty/invalid geometries, NaNs. Failing early with clear errors is safer than producing wrong distances.
**Key functions:**
- `validate_point_cloud_arrays(...)` — checks point count, finite coords, CRS presence, bounds sanity, and lat/lon swap.
- `check_coordinate_sanity(...)` — the actual lat/lon swap and bounds logic.
- `validate_and_repair_powerlines(...)` — drops empty geometries, repairs invalid ones with `shapely.make_valid()`, explodes to LineStrings, and validates bounds.

## `src/lpc/io_lidar.py`
**What it does:** Reads LAS/LAZ files using `laspy`.
**Why:** Isolates file-format details from the rest of the pipeline.
**Key function:**
- `load_point_cloud(path, source_crs_override=..., vertical_units=..., bbox=..., max_points=...)` — reads XYZ + classification, extracts CRS from the LAS header (or uses override), unwraps compound WKT, converts Z to metres, optionally crops/thins, validates arrays, and returns a `PointCloud` dataclass.

## `src/lpc/io_vectors.py`
**What it does:** Loads power-line vectors from a local GeoJSON or fetches them from OpenStreetMap Overpass.
**Why:** The user may already have a vector file, or may want to query OSM by bounding box. The fetch is cached to a local file so the API is called at most once.
**Key functions:**
- `load_power_lines(...)` — local file first; if missing and bbox is provided, fetch + cache + load.
- `fetch_overpass_power_lines(...)` — POSTs an Overpass query for `power=line` and converts the JSON to GeoJSON.
- `overpass_json_to_geojson(...)` — turns OSM nodes/ways into LineString features.
- `save_geojson(...)` — writes the cache file.

## `src/lpc/vegetation.py`
**What it does:** Picks which LiDAR points are vegetation candidates.
**Why:** We only care about vegetation encroachment. Classified LAS files already label vegetation (ASPRS classes 3/4/5). Unclassified files need a fallback.
**Key functions:**
- `select_vegetation_points(...)` — uses class codes when available; otherwise falls back to height-above-ground (HAG) and logs why. In fallback mode it can exclude known non-vegetation classes via `hag_exclude_class_codes`.
- `estimate_ground_elevation(...)` — simple grid-minimum ground estimate (cheap approximation, not a full DEM).

## `src/lpc/conductors.py`
**What it does:** Turns 2D power-line geometries into simple 3D conductor segments.
**Why:** The vector line usually has no Z. To measure 3D clearance, we need an approximate conductor height.
**Key functions:**
- `build_conductor_segments(...)` — for each span, samples ground elevation under start/mid/end, sets conductor top = ground + assumed height, applies sag at mid-span, and returns two 3D sub-segments per span.
- `ground_elevation_at_points(...)` — nearest-ground lookup (mean of k nearest ground points).

**Important approximation:** This is not a real catenary/survey model. It is a transparent screening assumption documented in logs/report.

## `src/lpc/distance.py`
**What it does:** Computes true 3D shortest distance from vegetation points to conductor segments.
**Why:** This is the core clearance calculation.
**Key functions:**
- `point_to_segment_distance_3d(points, a, b)` — vectorized NumPy math. Projects each point onto segment AB, clamps t to [0,1], returns distance and closest point. This is the function to know for interviews.
- `compute_clearances(...)` — uses a `scipy.spatial.cKDTree` over vegetation XY to test only nearby candidates, then keeps the minimum distance per point.

## `src/lpc/clustering.py`
**What it does:** Groups flagged points into clusters per span and ranks spans.
**Why:** A single tree can produce many nearby points; clustering makes the output actionable. Ranking by minimum clearance puts the worst spans first.
**Key functions:**
- `cluster_points_xy(...)` — simple connected-components clustering using `cKDTree.query_pairs`.
- `build_span_summaries(...)` — aggregates per-span min/mean clearance, point count, cluster count, and worst-point location.

## `src/lpc/report.py`
**What it does:** Builds output tables and the Markdown report.
**Why:** Results need to be readable by humans and easy to load into GIS/tools.
**Key functions:**
- `flagged_points_to_frames(...)` — converts results to GeoDataFrame/CSV-friendly DataFrame (including the LAS class code).
- `write_outputs(...)` — writes GeoJSON, CSVs, and report.md.
- `build_report_markdown(...)` — creates the report with counts, a flagged-points-by-LAS-class table, parameters, data-quality findings, and limitations. When the HAG fallback is used it adds an explicit warning that flagged points may include non-vegetation objects.

## `src/lpc/viz.py`
**What it does:** Creates visual outputs.
**Why:** A map and a profile plot make the results easy to inspect and explain.
**Key functions:**
- `make_clearance_map(...)` — Folium HTML map with power lines and flagged points colored by clearance.
- `plot_worst_span(...)` — Matplotlib plan/profile plot for the worst span (conductor model + flagged points).

## `src/lpc/pipeline.py`
**What it does:** Orchestrates the whole workflow end-to-end.
**Why:** Keeps the “glue” in one place so the CLI/demo only need to call one function.
**Key function:**
- `run_pipeline(cfg)` — load → validate → reproject → select vegetation → build conductors → compute distances → flag → cluster → visualize → write report. Returns a `PipelineResult` summary.

## `src/lpc/demo.py`
**What it does:** Generates a tiny synthetic LAS and power line, then runs the pipeline.
**Why:** Lets anyone test the project in seconds with no downloads and no network. It also provides a deterministic planted-encroachment case for tests.
**Key functions:**
- `write_synthetic_las(...)` / `write_synthetic_powerline_geojson(...)` — create fake but realistic inputs.
- `run_demo(output_dir)` — runs the real pipeline on the synthetic data.

## Tests (`tests/`)

- `test_distance.py` — known-answer tests for 3D point-to-segment distance (middle, endpoints, vertical, degenerate, vectorized).
- `test_crs.py` — UTM zone estimation and reprojection round trips.
- `test_validate.py` — swapped lon/lat detection and invalid geometry repair.
- `test_demo.py` — end-to-end offline demo flags planted points and writes outputs; locks the documented demo numbers.
- `test_report.py` — fallback warning, “flagged points” wording, and LAS class breakdown.
- `test_overpass.py` — Overpass fetch is mocked; caching, timeout, and retry/backoff behavior are verified (no network).
- `test_cli.py` — CLI smoke tests (mocked) for `--version`, `demo`, and `run`.
- `test_config.py` / `test_vegetation.py` — config validation and vegetation/HAG fallback coverage.
- `test_lidar_and_units.py` — compound WKT, vertical-unit conversion, bbox crop, and `max_points` thinning.

## Interview talking points

- **Why metric CRS?** Distance in degrees is not a physical length; UTM gives meters.
- **Why a spatial index?** Avoid checking every point against every segment (scales better).
- **Why vectorized distance?** NumPy does the math fast and clearly for many points at once.
- **Why the HAG fallback?** Real LiDAR is sometimes unclassified; we still need a reasonable vegetation proxy.
- **What is approximate?** Conductor height and sag are simplified assumptions; results are screening-level.
