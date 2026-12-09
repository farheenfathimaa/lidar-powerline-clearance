# Screenshot Guide

This guide produces the four images used in the README. The two **worst-span**
images are copied directly from pipeline outputs; only the two **clearance maps**
need a browser screenshot.

Take map screenshots in a normal desktop browser. Headless browsers often miss
OpenStreetMap basemap tiles, leaving a blank or grey map.

## Files to produce

| README section | File | Source |
|---|---|---|
| Run A — synthetic clearance map | `docs/images/demo_clearance_map.png` | screenshot of `output/demo/clearance_map.html` |
| Run A — synthetic worst span | `docs/images/demo_worst_span.png` | copy `output/demo/worst_span_profile.png` |
| Run B — USGS clearance map | `docs/images/usgs_clearance_map.png` | screenshot of `output/usgs_run/clearance_map.html` |
| Run B — USGS worst span | `docs/images/usgs_worst_span.png` | copy `output/usgs_run/worst_span_profile.png` |

Only these PNGs under `docs/images/` are committed. Never commit `output/`,
`data/raw/`, or `data/cache/`.

## 1. Generate fresh outputs

From the repo root, with the virtualenv active:

```bash
source .venv/bin/activate
make demo
make real-demo
```

## 2. Copy the worst-span plots (no screenshot needed)

These are already exact pipeline outputs:

```bash
cp output/demo/worst_span_profile.png docs/images/demo_worst_span.png
cp output/usgs_run/worst_span_profile.png docs/images/usgs_worst_span.png
```

Do not crop or resize them; they are generated at 1950×750.

## 3. Screenshot the clearance maps

Open each map in a browser:

```bash
xdg-open output/demo/clearance_map.html
xdg-open output/usgs_run/clearance_map.html
```

For each one:

1. Wait until the OpenStreetMap basemap has fully loaded. You should see streets,
   land/water colours, the power line, and the flagged-point markers. No grey or
   white tile gaps.
2. Use a window about **1366×768**. The map fills the page, so the full visible
   page is the right framing. The existing `usgs_clearance_map.png` is a good
   reference for framing.
3. Capture **only the page content** — no browser tabs, toolbar, URL bar, desktop,
   or terminal.
   - Firefox: right-click the page → **Take Screenshot** (or `Ctrl+Shift+S`) →
     **Save visible**.
   - GNOME: `gnome-screenshot -a`, then drag over the map.
   - Flameshot: `flameshot gui`, then drag over the map.
4. Save or move the file to the exact path:

   ```text
   demo map → docs/images/demo_clearance_map.png
   USGS map → docs/images/usgs_clearance_map.png
   ```

The USGS map is a large HTML file with 2,000 marker points, so give it a few
seconds to settle before capturing.

### What must be visible

- Basemap tiles, not a blank/grey background.
- The power line.
- The flagged points (red/orange/green markers).
- The map at a zoom level where the line and points are in frame.

## 4. Verify the images

Run this from the repo root:

```bash
python - <<'PY'
from pathlib import Path
from PIL import Image, ImageStat

for p in [
    "docs/images/demo_clearance_map.png",
    "docs/images/demo_worst_span.png",
    "docs/images/usgs_clearance_map.png",
    "docs/images/usgs_worst_span.png",
]:
    im = Image.open(p).convert("RGB")
    std = ImageStat.Stat(im).stddev
    print(f"{p}: {im.width}x{im.height}, stddev={tuple(round(v, 1) for v in std)}")
    assert im.width >= 1000 and im.height >= 600, "image too small"
    assert max(std) > 10, "image looks blank"
print("all screenshots look valid")
PY
```

A very low `stddev` (near 0) means the capture is blank. Re-take it.

You can also check the file sizes:

```bash
ls -lh docs/images/*.png
```

## 5. Ask me to update the README

When the four files are in place, tell me and I will:

- embed both images under **Run A** and **Run B**,
- add captions and alt text,
- check that no `_test` or temporary files remain,
- run `make test` / ruff if anything outside docs changed,
- commit and push.

The README blocks will be:

```markdown
![Synthetic clearance map](docs/images/demo_clearance_map.png)

![Synthetic demo worst span](docs/images/demo_worst_span.png)
```

```markdown
![USGS clearance map](docs/images/usgs_clearance_map.png)

![USGS worst span](docs/images/usgs_worst_span.png)
```
