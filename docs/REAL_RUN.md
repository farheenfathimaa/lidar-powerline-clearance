# Real Run: USGS 3DEP LiDAR + OpenStreetMap Power Lines

This is the **real-world** counterpart to the offline synthetic demo. It runs the full
clearance pipeline on a public USGS 3DEP LiDAR tile near Portland, Oregon, with
OpenStreetMap `power=line` / `power=minor_line` vectors. It is still a **screening**
run, not a field-verified utility clearance survey.

For the no-network 30-second demo, see the main [README](../README.md#run-a-offline-synthetic-demo-30-seconds-no-network).

## What data is used

| Item | Value |
|---|---|
| Tile title | `USGS Lidar Point Cloud OR_OLCMetro_2019_A19 w2057n2792` |
| Project | `OR_OLCMetro_2019_A19` |
| Publisher / API | USGS The National Map (TNM) Access API (`tnmaccess.nationalmap.gov`) |
| Dataset | `Lidar Point Cloud (LPC)` / 3DEP |
| Product date (API) | 2022-12-16 |
| Exact download URL | `https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/OR_OLCMetro_2019_A19/OR_OLCMetro_2019/LAZ/USGS_LPC_OR_OLCMetro_2019_A19_w2057n2792.laz` |
| File size (API) | 48,390,460 bytes (46.1 MiB) |
| File format | LAZ, LAS 1.4, point format 6 |
| Raw point count | 8,726,224 |
| Power lines | OpenStreetMap via Overpass API, cached at `data/cache/portland_w2057n2792_power_lines.geojson` |
| Overpass bbox `[S,W,N,E]` | `[45.501384, -122.671161, 45.512521, -122.655323]` |

The LiDAR file is **not committed**. `data/raw/`, `data/cache/`, and `output/` are all gitignored.

## Exact reproduction steps

### 1. Install

```bash
python -m venv .venv
source .venv/bin/activate
pip install -e ".[dev]"
# or: make install
```

### 2. Download the tile (or skip if already present)

```bash
python scripts/download_usgs_tile.py
```

The helper asks the USGS TNM Access API for the product, prints the exact URL, and
downloads it to `data/raw/` only if it is missing. To see the URL without downloading:

```bash
python scripts/download_usgs_tile.py --dry-run
```

Actual output when the file was already present:

```text
Tile: USGS Lidar Point Cloud OR_OLCMetro_2019_A19 w2057n2792
URL:  https://rockyweb.usgs.gov/vdelivery/Datasets/Staged/Elevation/LPC/Projects/OR_OLCMetro_2019_A19/OR_OLCMetro_2019/LAZ/USGS_LPC_OR_OLCMetro_2019_A19_w2057n2792.laz
Size: 46.1 MB
Dest: data/raw/USGS_LPC_OR_OLCMetro_2019_A19_w2057n2792.laz
Already exists: data/raw/USGS_LPC_OR_OLCMetro_2019_A19_w2057n2792.laz (46.1 MB) — skipping download.
```

### 3. Run from a clean output state

```bash
rm -rf output/usgs_run
make real-demo
# equivalent to:
#   python scripts/download_usgs_tile.py
#   python -m lpc run --config demo/usgs_run/config.yaml
```

If the power-line cache is absent, the first run fetches the lines from Overpass and
caches them; later runs read the local file and make no Overpass call.

## Results from the run on this machine

Command:

```bash
make real-demo
# runs: python scripts/download_usgs_tile.py
#       python -m lpc run --config demo/usgs_run/config.yaml
```

CLI output:

```text
Clearance analysis complete.
  Output dir:        /home/farheen/codesss/lidar-powerline-clearance/output/usgs_run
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
  Report:            /home/farheen/codesss/lidar-powerline-clearance/output/usgs_run/report.md
```

Key log lines from the same run:

```text
Reading point cloud: .../data/raw/USGS_LPC_OR_OLCMetro_2019_A19_w2057n2792.laz
Point cloud vertical units: meters (vertical CRS EPSG:5703 (NAVD88 height - Geoid12B (m)) (meter)).
Point cloud has 8726224 points (> max_points=5000000); thinned deterministically by stride 2 to 4363112 points.
Reprojected point cloud: 4363112 points, density 4.3633 pts/m^2 over 999960.0 m^2
Loading power lines from local file: .../data/cache/portland_w2057n2792_power_lines.geojson
Power-line layer: 10 line features, bounds=(-122.667849, 45.458401, -122.581079, 45.541491), crs=EPSG:4326
Using target metric CRS: EPSG:6350 (NAD83(2011) / Conus Albers)
Estimating ground elevation from 769103 ground-class points, cell_size=25.0m
Selected 1629770 vegetation-like points by height above ground [2.0, 60.0] m (of 4363112 total).
Built 122 3D conductor sub-segments across 61 spans.
Evaluated 468492 vegetation points near conductor segments (of 1629770 total vegetation points).
Built span summaries for 54 flagged spans.
Pipeline complete in 14.50s (peak RSS 898.6 MB). Flagged 17009 points across 54 spans (61 spans evaluated). Min clearance: 0.0142
```

### Result summary

| Metric | Value |
|---|---|
| Tile / source | `USGS Lidar Point Cloud OR_OLCMetro_2019_A19 w2057n2792` (USGS TNM Access API) |
| Raw points | 8,726,224 |
| Points analysed after thinning | 4,363,112 (`max_points: 5000000`, deterministic stride 2) |
| Point density | 4.3633 pts/m² |
| Source CRS | `NAD83(2011) / Conus Albers + NAVD88 height - Geoid12B (m)` (compound WKT) |
| Analysis CRS | `EPSG:6350 (NAD83(2011) / Conus Albers)` |
| Vertical units | metres (NAVD88 Geoid12B, `EPSG:5703`), scale factor 1.0 |
| Vegetation selection | **height-above-ground fallback** (no ASPRS classes 3/4/5 in tile) |
| Candidate points (HAG) | 1,629,770 |
| Spans evaluated | 61 |
| Points evaluated near conductors | 468,492 |
| Flagged points (< 6.0 m) | 17,009 |
| Flagged spans | 54 |
| Minimum clearance | 0.0142 m |
| Pipeline runtime | 14.50 s |
| Peak RSS | 898.6 MB |

### Flagged points by LAS class

From `output/usgs_run/report.md`:

```text
## Flagged Points by LAS Classification

| LAS class | Description | Flagged points |
| --- | --- | --- |
| 1 | Unclassified | 17009 |
```

All flagged points are class 1 (Unclassified). The HAG fallback excluded 276,159
points whose class code was in the configured non-vegetation list
(2, 6, 7, 9, 10, 11, 13, 14, 15, 16, 17, 18), but class 1 can still contain
buildings, poles, vehicles and bridge structures. This is why the results are
described as **flagged points**, not confirmed vegetation.

### Data-quality findings from the report

```text
- Point-count guard applied (max_points=5000000): thinned deterministically from 8726224 to 4363112 points.
- 1 of 10 power-line feature(s) fell completely outside the point cloud tile footprint (+25.0m buffer) and were skipped.
- 6 power-line feature(s) extended outside the point cloud tile footprint and were clipped to tile bounds (+25.0m buffer).
- Conductor heights are approximated as ground + assumed height - constant mid-span sag (not engineering-grade).
- Vegetation selection used fallback: no vegetation class codes [3, 4, 5] found in data (present: [1, 2, 7, 9, 17, 18, 20]); used HAG in [2.0, 60.0] m; excluded 276159 non-vegetation classified points (classes [2, 6, 7, 9, 10, 11, 13, 14, 15, 16, 17, 18]).
```

## Problems hit and how I fixed them

These are the real-data issues handled in the code changes (see the
`adding real data` commit in `git log`). They are described here as implemented,
not as a promise that the result is survey-grade.

### 1. Compound-WKT CRS extraction

The USGS LAZ embeds a `COMPD_CS` (compound) WKT in the LAS WKT VLR (record 2112):
`NAD83(2011) / Conus Albers + NAVD88 height - Geoid12B (m)`. Passing a compound
CRS straight into distance/reprojection code is at best ambiguous and at worst
rejected because the horizontal and vertical parts need different handling.

**Fix:** `io_lidar._extract_wkt_from_vlrs()` reads the WKT VLR, and
`crs.extract_horizontal_crs()` unwraps a compound CRS to its non-vertical
horizontal component. With `target_crs: null`, the pipeline therefore selects the
metric horizontal CRS `EPSG:6350` and leaves elevation handling separate.

### 2. Vertical-unit detection

USGS tiles are not always in metres. Some are in international feet or US survey
feet, and using those Z values directly would make every clearance number wrong.

**Fix:** `crs.detect_vertical_units()` inspects, in order, the vertical sub-CRS
axis unit, the LAS `VerticalUnitsGeoKey` (4099), and the WKT `VERT_CS`/`VERTCRS`
block. `io_lidar.load_point_cloud()` converts Z to metres when needed. For this
tile it detected `EPSG:5703` (`NAVD88 height - Geoid12B (m)`), so the factor was
**1.0** and no conversion was applied. The detection path is what matters for
other tiles, not this particular factor.

### 3. `max_points` thinning

Reading and analysing all 8.73 million points made the run unnecessarily heavy
for a screening pass. The pipeline needed a deterministic, documented cap.

**Fix:** `load_point_cloud(..., max_points=...)` applies a deterministic stride
before analysis. The real config uses `max_points: 5000000`, so
8,726,224 points were reduced by stride 2 to 4,363,112. The thinning is
reproducible (every second point), and the report records both the raw and
analysed counts. Density is computed after thinning (4.3633 pts/m²).

### 4. `hag_exclude_class_codes`

This tile has classes `[1, 2, 7, 9, 17, 18, 20]` and **none** of the ASPRS
vegetation classes `[3, 4, 5]`. The height-above-ground fallback would otherwise
treat buildings, water, noise, bridge decks and similar objects as vegetation.

**Fix:** the fallback accepts `hag_exclude_class_codes` and removes known
non-vegetation classes when classification is available. In this run it excluded
276,159 points that passed the 2 m height test but belonged to a configured
non-vegetation class. It does **not** make class 1 reliable: all 17,009 flagged
points are still class 1 Unclassified, so the output must be reviewed as
screening candidates rather than confirmed trees.

### 5. Overpass timeout / retries

The first Overpass request for the power lines can time out or return a
rate-limit/5xx response, especially for a public API. A single failed request
would otherwise abort the whole run.

**Fix:** the Overpass client now sends an explicit `[out:json][timeout:N]`
query and HTTP timeout, sets a descriptive `User-Agent`, retries transient
failures (HTTP 429/500/502/503/504 and request/non-JSON errors) with exponential
backoff, and caches the result as GeoJSON. The reproduction above used the
existing cache, so it made no Overpass request; the retry path is covered by
mocked tests in `tests/test_overpass.py`.

## Limitations (read before using the numbers)

- **No conductor heights in OSM.** Heights are modelled as
  `ground + assumed_conductor_height_m - sag`.
- **Sag is a constant mid-span dip**, not a catenary and not temperature/loading
  dependent.
- **This tile is unclassified for vegetation.** The HAG fallback can flag
  buildings, poles, vehicles, bridges and other non-vegetation objects. The
  report's class breakdown and warning make this explicit.
- **Results are screening-level and not field-verified.**
- **OSM data is community-contributed** and may be incomplete or simplified.
- The LiDAR Z is used in NAVD88 metres as provided; no geoid transformation to
  another vertical datum is performed.
