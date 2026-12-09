"""End-to-end demo test (runs fully offline on synthetic data)."""

from __future__ import annotations

from pathlib import Path

import pytest

from lpc.demo import run_demo


def test_demo_run_flags_planted_points(tmp_path: Path) -> None:
    out_dir = tmp_path / "demo_out"
    result = run_demo(output_dir=out_dir)

    # The demo is deterministic; these are the documented demo numbers.
    assert result.total_points == 685
    assert result.vegetation_points == 260
    assert result.flagged_points == 9
    assert result.flagged_spans == 1
    assert result.min_clearance_m == pytest.approx(0.301, abs=1e-3)

    # The demo plants encroaching vegetation points near the conductor.
    assert result.flagged_points > 0, "Demo should flag the planted encroachment points"
    assert result.total_points > 0
    assert result.vegetation_points > 0
    assert result.evaluated_points > 0
    assert result.flagged_spans >= 1
    assert result.min_clearance_m is not None
    assert result.min_clearance_m < 6.0
    # Planted points are very close (around 0-2m clearance)
    assert result.min_clearance_m < 3.0
    assert result.vegetation_method == "classification"
    assert "32613" in result.target_crs

    # Output artifacts exist
    assert (out_dir / "report.md").exists()
    assert (out_dir / "flagged_points.geojson").exists()
    assert (out_dir / "flagged_points.csv").exists()
    assert (out_dir / "span_summary.csv").exists()
    assert (out_dir / "clearance_map.html").exists()
    assert (out_dir / "worst_span_profile.png").exists()
    assert (out_dir / "demo_config.yaml").exists()
    assert (out_dir / "synthetic_data" / "demo_points.las").exists()
    assert (out_dir / "synthetic_data" / "demo_powerline.geojson").exists()

    # Report contains key info
    report = (out_dir / "report.md").read_text(encoding="utf-8")
    assert "Clearance limit" in report
    assert "Limitations" in report
    assert "Flagged points" in report
    # Classification mode still reports the per-class breakdown.
    assert "## Flagged Points by LAS Classification" in report
    assert "| 5 | High vegetation | 9 |" in report

    # Flagged CSV has rows
    csv_text = (out_dir / "flagged_points.csv").read_text(encoding="utf-8")
    lines = [line for line in csv_text.strip().splitlines() if line.strip()]
    assert len(lines) > 1  # header + at least one row
