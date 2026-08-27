.PHONY: install lock up down lint typecheck test security demo dashboard clean

VENV := .venv
PYTHON := $(VENV)/bin/python
PIP := $(VENV)/bin/pip

# One-time setup. Everything else assumes this has already been run —
# `demo`/`lint`/`test` intentionally don't depend on it, matching a normal
# "set up once, run repeatedly" workflow rather than reinstalling on every
# invocation.
#
# Installs from requirements-lock.txt (hash-verified: `pip` refuses to
# install anything whose downloaded file doesn't match the pinned hash),
# not from pyproject.toml's `==` pins directly — those pin this project's
# direct dependencies exactly, but leave *transitive* dependencies free to
# resolve differently over time. The lock file pins and hash-verifies the
# entire installed tree, direct and transitive alike.
install:
	python3.11 -m venv $(VENV)
	$(PIP) install --upgrade pip
	$(PIP) install --require-hashes -r requirements-lock.txt
	$(PIP) install -e . --no-deps
	$(VENV)/bin/pre-commit install

# Regenerate requirements-lock.txt after changing pyproject.toml's
# dependencies. Note: pip-compile's own auto-generated header comment in
# the output claims `--no-index` even though this command doesn't pass
# it and does hit PyPI for real (verified with `-v`: it logs
# "https://pypi.org/simple" and "Collecting <pkg> (from ...)" for every
# package) — a known pip-tools cosmetic quirk in the header, not a sign
# the lock was resolved offline from whatever happened to be cached.
lock:
	$(VENV)/bin/pip-compile --extra=dev --generate-hashes --allow-unsafe \
		--output-file=requirements-lock.txt pyproject.toml

up:
	docker compose up -d --wait

down:
	docker compose down

lint:
	$(VENV)/bin/ruff check .
	$(VENV)/bin/ruff format --check .

typecheck:
	$(VENV)/bin/mypy --strict --config-file pyproject.toml connectors pipeline analysis scripts backend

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

# Brings up the dashboard (BUILD_PLAN Stage 7): Postgres, the FastAPI
# backend, and the built React/Vite frontend served by nginx — all under
# the `webapp` compose profile, so this never runs unless asked for.
# If 8000/8080 are already taken on your machine, override with e.g.
# `BACKEND_PORT=8123 FRONTEND_PORT=8181 make dashboard`.
dashboard:
	docker compose --profile webapp up -d --build --wait
	@echo
	@echo "==> Dashboard ready: http://localhost:$${FRONTEND_PORT:-8080}"
	@echo "==> Backend API directly: http://localhost:$${BACKEND_PORT:-8000}"

# Local-dev convenience: wipe generated/demo state (never anything
# version-controlled — all of these are already gitignored).
clean:
	docker compose down -v
	rm -rf data/raw/* data/processed/* docs/data_quality_report.md
