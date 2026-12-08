"""Configuration loading and validation."""

from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

import yaml

from lpc.crs import normalize_vertical_units


@dataclass(slots=True)
class Config:
    """Runtime configuration for the clearance pipeline.

    Distances/heights are in meters unless noted otherwise.
    """

    point_cloud: Path
    power_lines: Path
    output_dir: Path = Path("output")
    clearance_limit_m: float = 6.0
    assumed_conductor_height_m: float = 12.0
    sag_m: float = 1.0
    vegetation_class_codes: list[int] = field(default_factory=lambda: [3, 4, 5])
    hag_exclude_class_codes: list[int] = field(
        default_factory=lambda: [2, 6, 7, 9, 10, 11, 13, 14, 15, 16, 17, 18]
    )
    unclassified_veg_height_min_m: float = 2.0
    unclassified_veg_height_max_m: float = 60.0
    ground_sample_cell_m: float = 25.0
    target_crs: str | None = None
    source_point_cloud_crs: str | None = None
    source_power_lines_crs: str = "EPSG:4326"
    vertical_units: str = "auto"
    bbox: list[float] | None = None  # [south, west, north, east] WGS84 crop
    max_points: int | None = 5_000_000
    candidate_radius_m: float = 25.0
    cluster_distance_m: float = 3.0
    overpass_bounding_box: list[float] | None = None  # [south, west, north, east] WGS84
    overpass_include_minor_lines: bool = False
    overpass_timeout_s: int = 60
    overpass_retries: int = 1

    @property
    def has_overpass_bbox(self) -> bool:
        return self.overpass_bounding_box is not None


def _as_path(value: Any, base: Path) -> Path:
    path = Path(str(value))
    if not path.is_absolute():
        path = (base / path).resolve()
    return path


def _parse_wgs84_bbox(raw_bbox: Any, *, key_name: str) -> list[float] | None:
    if raw_bbox is None:
        return None
    if not (
        isinstance(raw_bbox, list)
        and len(raw_bbox) == 4
        and all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in raw_bbox)
    ):
        raise ValueError(f"{key_name} must be [south, west, north, east] as four numbers.")
    south, west, north, east = [float(v) for v in raw_bbox]
    if not (-90 <= south < north <= 90 and -180 <= west < east <= 180):
        raise ValueError(f"{key_name} has invalid WGS84 bounds or ordering.")
    return [south, west, north, east]


def load_config(config_path: str | Path) -> Config:
    """Load a YAML config file into a :class:`Config`.

    Relative paths in the config are resolved against the config file's directory.
    """
    config_path = Path(config_path).resolve()
    if not config_path.exists():
        raise FileNotFoundError(f"Config file not found: {config_path}")
    with config_path.open("r", encoding="utf-8") as fh:
        raw = yaml.safe_load(fh) or {}
    if not isinstance(raw, dict):
        raise ValueError("Config file must contain a YAML mapping/object.")

    base = config_path.parent
    required = ["point_cloud", "power_lines"]
    missing = [k for k in required if k not in raw or raw[k] in (None, "")]
    if missing:
        raise ValueError(f"Missing required config keys: {', '.join(missing)}")

    overpass_bbox = _parse_wgs84_bbox(raw.get("overpass_bounding_box"), key_name="overpass_bounding_box")
    crop_bbox = _parse_wgs84_bbox(raw.get("bbox"), key_name="bbox")

    veg_codes = raw.get("vegetation_class_codes", [3, 4, 5])
    if not isinstance(veg_codes, list) or not all(isinstance(v, int) and not isinstance(v, bool) for v in veg_codes):
        raise ValueError("vegetation_class_codes must be a list of integers.")

    exclude_codes = raw.get(
        "hag_exclude_class_codes", [2, 6, 7, 9, 10, 11, 13, 14, 15, 16, 17, 18]
    )
    if not isinstance(exclude_codes, list) or not all(
        isinstance(v, int) and not isinstance(v, bool) for v in exclude_codes
    ):
        raise ValueError("hag_exclude_class_codes must be a list of integers.")

    raw_max_points = raw.get("max_points", 5_000_000)
    max_points: int | None
    if raw_max_points is None:
        max_points = None
    elif isinstance(raw_max_points, int) and not isinstance(raw_max_points, bool):
        max_points = raw_max_points
    else:
        raise ValueError("max_points must be a positive integer or null.")

    vertical_units = normalize_vertical_units(str(raw.get("vertical_units", "auto")))

    cfg = Config(
        point_cloud=_as_path(raw["point_cloud"], base),
        power_lines=_as_path(raw["power_lines"], base),
        output_dir=_as_path(raw.get("output_dir", "output"), base),
        clearance_limit_m=float(raw.get("clearance_limit_m", 6.0)),
        assumed_conductor_height_m=float(raw.get("assumed_conductor_height_m", 12.0)),
        sag_m=float(raw.get("sag_m", 1.0)),
        vegetation_class_codes=list(veg_codes),
        hag_exclude_class_codes=list(exclude_codes),
        unclassified_veg_height_min_m=float(raw.get("unclassified_veg_height_min_m", 2.0)),
        unclassified_veg_height_max_m=float(raw.get("unclassified_veg_height_max_m", 60.0)),
        ground_sample_cell_m=float(raw.get("ground_sample_cell_m", 25.0)),
        target_crs=raw.get("target_crs"),
        source_point_cloud_crs=raw.get("source_point_cloud_crs"),
        source_power_lines_crs=str(raw.get("source_power_lines_crs", "EPSG:4326")),
        vertical_units=vertical_units,
        bbox=crop_bbox,
        max_points=max_points,
        candidate_radius_m=float(raw.get("candidate_radius_m", 25.0)),
        cluster_distance_m=float(raw.get("cluster_distance_m", 3.0)),
        overpass_bounding_box=overpass_bbox,
        overpass_include_minor_lines=bool(raw.get("overpass_include_minor_lines", False)),
        overpass_timeout_s=int(raw.get("overpass_timeout_s", 60)),
        overpass_retries=int(raw.get("overpass_retries", 1)),
    )
    validate_config(cfg)
    return cfg


def validate_config(cfg: Config) -> None:
    """Validate config values and raise ``ValueError`` on bad input."""
    if cfg.clearance_limit_m <= 0:
        raise ValueError("clearance_limit_m must be > 0.")
    if cfg.assumed_conductor_height_m <= 0:
        raise ValueError("assumed_conductor_height_m must be > 0.")
    if cfg.sag_m < 0:
        raise ValueError("sag_m must be >= 0.")
    if cfg.sag_m >= cfg.assumed_conductor_height_m:
        raise ValueError("sag_m must be smaller than assumed_conductor_height_m.")
    if cfg.candidate_radius_m <= 0:
        raise ValueError("candidate_radius_m must be > 0.")
    if cfg.cluster_distance_m <= 0:
        raise ValueError("cluster_distance_m must be > 0.")
    if cfg.ground_sample_cell_m <= 0:
        raise ValueError("ground_sample_cell_m must be > 0.")
    if cfg.unclassified_veg_height_min_m < 0:
        raise ValueError("unclassified_veg_height_min_m must be >= 0.")
    if cfg.unclassified_veg_height_max_m <= cfg.unclassified_veg_height_min_m:
        raise ValueError("unclassified_veg_height_max_m must be greater than min.")
    if cfg.max_points is not None and cfg.max_points <= 0:
        raise ValueError("max_points must be > 0 when set.")
    if cfg.overpass_timeout_s <= 0:
        raise ValueError("overpass_timeout_s must be > 0.")
    if cfg.overpass_retries < 0:
        raise ValueError("overpass_retries must be >= 0.")
    normalize_vertical_units(cfg.vertical_units)
