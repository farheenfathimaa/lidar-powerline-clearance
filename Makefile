.PHONY: install demo test lint docker-build docker-demo clean

PYTHON ?= python3

install:
	$(PYTHON) -m pip install --upgrade pip
	$(PYTHON) -m pip install -e ".[dev]"

demo:
	$(PYTHON) -m lpc demo --output output/demo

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
	rm -rf .pytest_cache .ruff_cache .coverage htmlcov dist build src/*.egg-info output/demo
	find . -type d -name __pycache__ -exec rm -rf {} +
