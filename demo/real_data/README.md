# Real data demo

This folder contains a **real** LiDAR sample downloaded from the internet, plus a small demo
power-line overlay and config so the pipeline can be tested on real point-cloud data.

## Files

- `real_sample.laz` — real LAS/LAZ point cloud sample (LAS 1.2, ~1065 points, classes 1/2).
  Downloaded from the laspy project test data (public GitHub repo):
  https://github.com/laspy/laspy/raw/master/tests/data/simple.laz
- `powerline_overlay.geojson` — small demo line layer placed across the point cloud (same
  coordinate space) so the clearance workflow can run end-to-end.
- `config_real.yaml` — config for this real-data run.

## Notes

- The LAS file has **no embedded CRS**. The config supplies `source_point_cloud_crs`/`target_crs`
  as an explicit projected metric CRS assumption so distances are computed in meters.
- The LAS contains classes 1 (unclassified) and 2 (ground) only, so the pipeline demonstrates the
  **height-above-ground fallback** for vegetation selection.
- The power-line overlay is a demo/local vector layer (not OSM) because the sample lacks
  georeferenced metadata for a reliable OSM bbox query.
- The `.laz` file is gitignored (data files are not committed). Re-download it with:

```bash
curl -L -o demo/real_data/real_sample.laz "https://github.com/laspy/laspy/raw/master/tests/data/simple.laz"
```
