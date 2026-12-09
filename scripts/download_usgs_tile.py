#!/usr/bin/env python3
"""Download the USGS 3DEP LiDAR tile used by the real demo.

The tile is resolved through the USGS The National Map (TNM) Access API, then
downloaded to ``data/raw/``. The file is never committed (``data/raw/`` is
gitignored). If the file already exists, the download is skipped but the exact
source URL is still printed.

Usage:
    python scripts/download_usgs_tile.py
    python scripts/download_usgs_tile.py --dry-run
    python scripts/download_usgs_tile.py --force
"""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

import requests

TNM_PRODUCTS_URL = "https://tnmaccess.nationalmap.gov/api/v1/products"
DEFAULT_DATASET = "Lidar Point Cloud (LPC)"
# Bounding box of the USGS run in demo/usgs_run/config.yaml: [south, west, north, east]
DEFAULT_BBOX = [45.501384, -122.671161, 45.512521, -122.655323]
DEFAULT_TITLE_MATCH = "w2057n2792"
DEFAULT_OUTPUT_DIR = Path("data/raw")
USER_AGENT = "lidar-powerline-clearance/0.1 (screening CLI)"


def find_tnm_product(
    *,
    bbox: list[float],
    dataset: str,
    title_match: str,
    timeout_s: int = 60,
) -> dict:
    """Return the TNM Access API product record matching ``title_match``."""
    south, west, north, east = bbox
    params = {
        "datasets": dataset,
        "bbox": f"{west},{south},{east},{north}",
        "outputFormat": "JSON",
        "max": 100,
    }
    resp = requests.get(
        TNM_PRODUCTS_URL,
        params=params,
        headers={"User-Agent": USER_AGENT},
        timeout=timeout_s,
    )
    resp.raise_for_status()
    items = resp.json().get("items", [])
    matches = [item for item in items if title_match in str(item.get("title", ""))]
    if not matches:
        raise RuntimeError(
            f"No TNM product matched title substring {title_match!r} in bbox {bbox}. "
            "Check the bbox or product title."
        )
    # Prefer the smallest exact match if the API ever returns more than one.
    return sorted(matches, key=lambda item: int(item.get("sizeInBytes") or 0))[0]


def download_file(url: str, dest: Path, *, timeout_s: int = 120) -> int:
    """Stream ``url`` to ``dest`` atomically, returning the number of bytes written."""
    dest.parent.mkdir(parents=True, exist_ok=True)
    tmp = dest.with_name(dest.name + ".part")
    written = 0
    try:
        with requests.get(
            url,
            headers={"User-Agent": USER_AGENT},
            stream=True,
            timeout=timeout_s,
        ) as resp:
            resp.raise_for_status()
            with tmp.open("wb") as fh:
                for chunk in resp.iter_content(chunk_size=1024 * 1024):
                    if chunk:
                        fh.write(chunk)
                        written += len(chunk)
        tmp.replace(dest)
    finally:
        if tmp.exists():
            tmp.unlink()
    return written


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output-dir", type=Path, default=DEFAULT_OUTPUT_DIR)
    parser.add_argument("--bbox", nargs=4, type=float, default=DEFAULT_BBOX, metavar=("S", "W", "N", "E"))
    parser.add_argument("--dataset", default=DEFAULT_DATASET)
    parser.add_argument("--title-match", default=DEFAULT_TITLE_MATCH)
    parser.add_argument("--timeout", type=int, default=60, help="TNM API timeout in seconds.")
    parser.add_argument("--force", action="store_true", help="Re-download even if the file exists.")
    parser.add_argument("--dry-run", action="store_true", help="Resolve and print the URL without downloading.")
    args = parser.parse_args(argv)

    try:
        product = find_tnm_product(
            bbox=args.bbox,
            dataset=args.dataset,
            title_match=args.title_match,
            timeout_s=args.timeout,
        )
    except Exception as exc:  # network/API errors should be plainly reported
        print(f"ERROR: could not resolve the tile through the TNM Access API: {exc}", file=sys.stderr)
        return 1

    title = str(product.get("title", "")).strip()
    url = str(product.get("downloadURL", "")).strip()
    if not url:
        print("ERROR: TNM product has no downloadURL.", file=sys.stderr)
        return 1

    dest = args.output_dir / Path(url).name
    size_mb = int(product.get("sizeInBytes") or 0) / (1024 * 1024)

    print(f"Tile: {title}")
    print(f"URL:  {url}")
    print(f"Size: {size_mb:.1f} MB")
    print(f"Dest: {dest}")

    if args.dry_run:
        print("Dry run: not downloading.")
        return 0

    if dest.exists() and not args.force:
        print(f"Already exists: {dest} ({dest.stat().st_size / (1024 * 1024):.1f} MB) — skipping download.")
        return 0

    try:
        written = download_file(url, dest, timeout_s=max(args.timeout, 120))
    except Exception as exc:
        print(f"ERROR: download failed: {exc}", file=sys.stderr)
        return 1
    print(f"Downloaded {written / (1024 * 1024):.1f} MB to {dest}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
