# Smoke Test on a Public Sample File (Not a Real Corridor)

This folder contains a **smoke test** configuration using `laspy`'s tiny public test file (`simple.laz`: 1,065 points, classes 1/2, no embedded CRS) paired with a hand-drawn local power-line overlay in the same coordinate space.

It is **not** a real-world utility corridor test. Use `demo/usgs_run/config.yaml` (see [docs/REAL_RUN.md](../../docs/REAL_RUN.md)) for the genuine USGS 3DEP LiDAR + OpenStreetMap Overpass run.

## Files

- `real_sample.laz` — public `laspy` test LAS/LAZ file (LAS 1.2, 1,065 points, classes 1/2, no embedded CRS):
  https://github.com/laspy/laspy/raw/master/tests/data/simple.laz
- `powerline_overlay.geojson` — hand-drawn synthetic line placed over the sample coordinates so the pipeline can run end-to-end.
- `config_real.yaml` — smoke-test config (`source_point_cloud_crs: "EPSG:32632"` assumed).

## Re-download the sample LAZ (gitignored)

```bash
curl -L -o demo/real_data/real_sample.laz "https://github.com/laspy/laspy/raw/master/tests/data/simple.laz"
python -m lpc run --config demo/real_data/config_real.yaml
```
