"""Tests for config loading and validation."""

from __future__ import annotations

from pathlib import Path

import pytest

from lpc.config import load_config


def _write_config(tmp_path: Path, text: str) -> Path:
    p = tmp_path / "config.yaml"
    p.write_text(text, encoding="utf-8")
    return p


def test_load_config_minimal(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
point_cloud: data/tile.laz
power_lines: data/lines.geojson
""",
    )
    cfg = load_config(cfg_path)
    assert cfg.point_cloud.name == "tile.laz"
    assert cfg.power_lines.name == "lines.geojson"
    assert cfg.clearance_limit_m == 6.0
    assert cfg.target_crs is None


def test_load_config_rejects_missing_required(tmp_path: Path) -> None:
    cfg_path = _write_config(tmp_path, "point_cloud: data/tile.laz\n")
    with pytest.raises(ValueError, match="Missing required"):
        load_config(cfg_path)


def test_load_config_rejects_bad_bbox(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
point_cloud: data/tile.laz
power_lines: data/lines.geojson
overpass_bounding_box: [1, 2, 3]
""",
    )
    with pytest.raises(ValueError, match="overpass_bounding_box"):
        load_config(cfg_path)


def test_load_config_rejects_invalid_values(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
point_cloud: data/tile.laz
power_lines: data/lines.geojson
clearance_limit_m: -1
""",
    )
    with pytest.raises(ValueError, match="clearance_limit_m"):
        load_config(cfg_path)


def test_load_config_rejects_sag_too_large(tmp_path: Path) -> None:
    cfg_path = _write_config(
        tmp_path,
        """
point_cloud: data/tile.laz
power_lines: data/lines.geojson
assumed_conductor_height_m: 10
sag_m: 10
""",
    )
    with pytest.raises(ValueError, match="sag_m"):
        load_config(cfg_path)
