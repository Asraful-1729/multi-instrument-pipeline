.PHONY: install up down lint typecheck test security demo clean

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

# One-time setup. Everything else assumes this has already been run —
# `demo`/`lint`/`test` intentionally don't depend on it, matching a normal
# "set up once, run repeatedly" workflow rather than reinstalling on every
# invocation.
install:
	python3.11 -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install -e ".[dev]"
	$(PIP) install pre-commit==4.6.2
	$(VENV)/bin/pre-commit install

up:
	docker compose up -d --wait

down:
	docker compose down

lint:
	$(VENV)/bin/ruff check .
	$(VENV)/bin/ruff format --check .

typecheck:
	$(VENV)/bin/mypy --strict --config-file pyproject.toml connectors pipeline analysis scripts

# Needs Postgres up: the full suite (unlike pre-commit's fast subset)
# includes the `integration`-marked tests that need it.
test: up
	$(VENV)/bin/pytest --cov --cov-report=term-missing

# Dependency vulnerability scan (BUILD_PLAN task 6.5) — audits every
# installed package (this project's pins plus their transitive
# dependencies) against the PyPA advisory database.
security:
	$(VENV)/bin/pip-audit

# The one-command, clone-and-run demo (BUILD_PLAN Stage 6 acceptance
# criterion). Resets the Postgres volume first: without that, a second
# `make demo` run would report on the *cumulative* history of every past
# run mixed together (this pipeline's audit trail is deliberately
# permanent — see Stage 3 — so a repeatable, from-scratch demo needs a
# from-scratch database, not code that special-cases "demo mode").
demo:
	@echo "==> Resetting Postgres for a clean, reproducible run..."
	docker compose down -v
	docker compose up -d --wait
	@echo "==> Applying migrations..."
	$(PYTHON) -m pipeline migrate
	@echo "==> Generating synthetic sample data (scripts/generate_sample_data.py)..."
	$(PYTHON) scripts/generate_sample_data.py
	@echo "==> Running the full pipeline: freshness check -> ingest every connector -> cross-instrument join..."
	$(PYTHON) -m pipeline run
	@echo "==> Generating the data quality report..."
	$(PYTHON) -m pipeline.reports.data_quality
	@echo
	@echo "==> docs/data_quality_report.md:"
	@echo
	@cat docs/data_quality_report.md

# Local-dev convenience: wipe generated/demo state (never anything
# version-controlled — all of these are already gitignored).
clean:
	docker compose down -v
	rm -rf data/raw/* data/processed/* docs/data_quality_report.md
