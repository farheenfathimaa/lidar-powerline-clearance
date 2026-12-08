"""CLI smoke tests."""

from __future__ import annotations

from pathlib import Path
from unittest.mock import patch

from typer.testing import CliRunner

from lpc.cli import app
from lpc.pipeline import PipelineResult

runner = CliRunner()


def _fake_result(output_dir: Path) -> PipelineResult:
    return PipelineResult(
        output_dir=output_dir,
        total_points=100,
        vegetation_points=20,
        evaluated_points=10,
        flagged_points=2,
        flagged_spans=1,
        min_clearance_m=1.23,
        vegetation_method="classification",
        vegetation_reason="matched",
        target_crs="EPSG:32613",
        output_paths={},
    )


def test_cli_version() -> None:
    result = runner.invoke(app, ["--version"])
    assert result.exit_code == 0
    assert "lidar-powerline-clearance" in result.stdout


def test_cli_demo_command(tmp_path: Path) -> None:
    out = tmp_path / "out"
    fake = _fake_result(out)
    with patch("lpc.demo.run_demo", return_value=fake) as mock_run:
        result = runner.invoke(app, ["demo", "--output", str(out)])
    assert result.exit_code == 0, result.stdout
    mock_run.assert_called_once()
    assert "Demo complete" in result.stdout
    assert "Flagged points" in result.stdout


def test_cli_run_command(tmp_path: Path) -> None:
    # Create a minimal config file (the command checks exists=True)
    cfg_path = tmp_path / "config.yaml"
    cfg_path.write_text("point_cloud: x\npower_lines: y\n", encoding="utf-8")

    fake = _fake_result(tmp_path / "out")

    with patch("lpc.config.load_config") as mock_load, patch("lpc.pipeline.run_pipeline", return_value=fake) as mock_run:
        mock_load.return_value = object()
        result = runner.invoke(app, ["run", "--config", str(cfg_path)])

    assert result.exit_code == 0, result.stdout
    mock_load.assert_called_once()
    mock_run.assert_called_once()
    assert "Clearance analysis complete" in result.stdout
