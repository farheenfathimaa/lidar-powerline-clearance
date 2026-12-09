"""Tests for Markdown report content: fallback warning and LAS class breakdown."""

from __future__ import annotations

import pandas as pd

from lpc.report import build_report_markdown


def _config_summary() -> dict:
    return {
        "point_cloud": "tile.laz",
        "power_lines": "lines.geojson",
        "output_dir": "output",
        "target_crs": "EPSG:6350 (NAD83(2011) / Conus Albers)",
        "clearance_limit_m": 6.0,
        "assumed_conductor_height_m": 12.0,
        "sag_m": 1.0,
    }


def _stats(**overrides) -> dict:
    stats = {
        "raw_crs": "NAD83(2011) / Conus Albers + NAVD88 height",
        "vertical_units": "meters",
        "vertical_scale_factor": 1.0,
        "vegetation_method": "height_above_ground",
        "vegetation_points": 1000,
        "total_points": 4000,
        "raw_point_count": 8000,
        "density_pts_per_m2": 4.0,
        "spans_evaluated": 5,
        "evaluated_points": 500,
        "flagged_points": 4,
        "flagged_spans": 2,
        "min_clearance_m": 0.5,
        "runtime_s": 1.2,
        "peak_memory_mb": 100.0,
        "quality_findings": ["Vegetation selection used fallback: no vegetation classes."],
        "flagged_classification_counts": {1: 3, 6: 1},
    }
    stats.update(overrides)
    return stats


def test_report_hag_fallback_warns_and_breaks_down_classes() -> None:
    report = build_report_markdown(
        config_summary=_config_summary(),
        stats=_stats(),
        span_summary_df=pd.DataFrame(),
        output_paths={},
    )

    # Honest fallback warning and "flagged points" wording.
    assert "Warning — height-above-ground fallback" in report
    assert "buildings, poles, vehicles, bridge structures" in report
    assert "Candidate points selected for screening (HAG fallback; may include non-vegetation)" in report
    assert "Vegetation candidate points" not in report
    assert "Results are screening-level and have not been field-verified." in report

    # Class breakdown table with ASPRS descriptions.
    assert "## Flagged Points by LAS Classification" in report
    assert "| 1 | Unclassified | 3 |" in report
    assert "| 6 | Building | 1 |" in report
    assert "is **not** proof that the point is vegetation" in report


def test_report_classification_mode_has_no_fallback_warning() -> None:
    report = build_report_markdown(
        config_summary=_config_summary(),
        stats=_stats(
            vegetation_method="classification",
            flagged_classification_counts={5: 4},
        ),
        span_summary_df=pd.DataFrame(),
        output_paths={},
    )

    assert "height-above-ground fallback" not in report
    assert "Vegetation candidate points: 1000" in report
    assert "| 5 | High vegetation | 4 |" in report
    assert "Vegetation selection relies on ASPRS vegetation class codes" in report


def test_report_without_classification_codes_says_breakdown_unavailable() -> None:
    report = build_report_markdown(
        config_summary=_config_summary(),
        stats=_stats(flagged_classification_counts={}),
        span_summary_df=pd.DataFrame(),
        output_paths={},
    )

    assert "No LAS classification codes were available" in report
