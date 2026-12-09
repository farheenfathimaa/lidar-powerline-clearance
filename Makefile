.PHONY: install demo real-demo test lint format docker-build docker-demo clean

# Use the local virtualenv by default when it exists; fall back to python3 (e.g. CI).
PYTHON ?= $(shell test -x .venv/bin/python && echo .venv/bin/python || echo python3)

install:
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev]"

demo:
	$(PYTHON) -m lpc demo --output output/demo

real-demo:
	$(PYTHON) scripts/download_usgs_tile.py
	$(PYTHON) -m lpc run --config demo/usgs_run/config.yaml

test:
	$(PYTHON) -m pytest --cov=lpc --cov-report=term-missing --cov-fail-under=80

lint:
	$(PYTHON) -m ruff check src tests

format:
	$(PYTHON) -m ruff check --fix src tests

docker-build:
	docker build -t lidar-powerline-clearance:latest .

docker-demo:
	docker compose run --rm demo

clean:
	rm -rf .pytest_cache .ruff_cache .coverage htmlcov dist build src/*.egg-info output/demo output/usgs_run
	find . -type d -name __pycache__ -exec rm -rf {} +
