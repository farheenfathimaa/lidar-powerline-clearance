"""Command-line interface for lidar-powerline-clearance."""

from __future__ import annotations

import logging
from pathlib import Path

import typer

from lpc import __version__

app = typer.Typer(
    name="lpc",
    help="Find vegetation points too close to power-line conductors using open LiDAR and power-line vectors.",
    add_completion=False,
    no_args_is_help=True,
)

LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"


def _setup_logging(verbose: bool = False) -> None:
    level = logging.DEBUG if verbose else logging.INFO
    logging.basicConfig(level=level, format=LOG_FORMAT)
    # Quiet noisy libs a bit
    logging.getLogger("fiona").setLevel(logging.WARNING)
    logging.getLogger("pyogrio").setLevel(logging.WARNING)
    logging.getLogger("matplotlib").setLevel(logging.WARNING)


def _version_callback(value: bool) -> None:
    if value:
        typer.echo(f"lidar-powerline-clearance {__version__}")
        raise typer.Exit()


@app.callback()
def main(
    version: bool | None = typer.Option(
        None,
        "--version",
        callback=_version_callback,
        is_eager=True,
        help="Show version and exit.",
    ),
    verbose: bool = typer.Option(False, "--verbose", "-v", help="Enable debug logging."),
) -> None:
    """LiDAR power-line clearance screening CLI."""
    _setup_logging(verbose=verbose)


@app.command()
def run(
    config: Path = typer.Option(
        ...,
        "--config",
        "-c",
        exists=True,
        file_okay=True,
        dir_okay=False,
        readable=True,
        help="Path to YAML config file.",
    ),
) -> None:
    """Run the clearance pipeline using a YAML config."""
    from lpc.config import load_config
    from lpc.pipeline import run_pipeline

    cfg = load_config(config)
    result = run_pipeline(cfg)
    typer.echo("")
    typer.echo("Clearance analysis complete.")
    typer.echo(f"  Output dir:        {result.output_dir}")
    typer.echo(f"  Total points:      {result.total_points}")
    typer.echo(f"  Density (pts/m^2): {result.density_pts_per_m2}")
    typer.echo(f"  Vegetation points: {result.vegetation_points} ({result.vegetation_method})")
    typer.echo(f"  Spans evaluated:   {result.spans_evaluated}")
    typer.echo(f"  Evaluated points:  {result.evaluated_points}")
    typer.echo(f"  Flagged points:    {result.flagged_points}")
    typer.echo(f"  Flagged spans:     {result.flagged_spans}")
    typer.echo(f"  Min clearance (m): {result.min_clearance_m}")
    typer.echo(f"  Target CRS:        {result.target_crs}")
    typer.echo(f"  Vertical units:    {result.vertical_units}")
    typer.echo(f"  Runtime (s):       {result.runtime_s}")
    typer.echo(f"  Peak RSS (MB):     {result.peak_memory_mb}")
    typer.echo(f"  Report:            {result.output_dir / 'report.md'}")


@app.command()
def demo(
    output: Path = typer.Option(
        Path("output/demo"),
        "--output",
        "-o",
        help="Output directory for demo data and results.",
    ),
) -> None:
    """Generate synthetic data and run the full pipeline offline."""
    from lpc.demo import run_demo

    result = run_demo(output_dir=output)
    typer.echo("")
    typer.echo("Demo complete.")
    typer.echo(f"  Output dir:        {result.output_dir}")
    typer.echo(f"  Total points:      {result.total_points}")
    typer.echo(f"  Vegetation points: {result.vegetation_points}")
    typer.echo(f"  Flagged points:    {result.flagged_points}")
    typer.echo(f"  Flagged spans:     {result.flagged_spans}")
    typer.echo(f"  Min clearance (m): {result.min_clearance_m}")
    typer.echo(f"  Target CRS:        {result.target_crs}")
    typer.echo(f"  Report:            {result.output_dir / 'report.md'}")


if __name__ == "__main__":
    app()
