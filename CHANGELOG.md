# Changelog

All notable changes to this project are documented here. Format loosely
follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/); see
[`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) for the full task-by-task build
history, including every decision, gap, and bug found along the way.

## [1.1.0] — 2026-08-27

Web dashboard, requested as new scope beyond the original `docs/BUILD_PLAN.md`
Stages 0–6 (`v1.0.0`/`v1.0.1`). Tracked as Stage 7.

### Added

- **`backend/`** (FastAPI + uvicorn) — read routes (`GET /api/report`,
  `/api/ingestion-runs`, `/api/dead-letters`, `/api/join`) reusing the
  existing report/join query logic directly (no duplicated business logic
  between the CLI and the API), and action routes (`POST
  /api/actions/{migrate,generate-sample-data,run,reset}`), each a thin
  wrapper over an already-tested pipeline function. `reset` is a real
  destructive action (truncates every data table), documented as such.
- **`frontend/`** (React + TypeScript + Vite) — an `OverviewStats` view
  (per-connector stats + headline stat tiles), a `JoinPanel` (match rates +
  bounded matched/unmatched previews), a filterable `DeadLettersTable`, a
  `RunHistoryTable` with a status pill, and an `ActionsPanel` wired to every
  backend action (with an inline confirm/cancel step before `reset`, not a
  plain button). Built against the same reference color palette used
  elsewhere for status colors (fixed, never themed) and chart chrome.
- **Docker wiring** — `backend/Dockerfile` (editable install, matching
  `pipeline/db.py`'s source-tree-relative migration lookup) and
  `frontend/Dockerfile` (multi-stage `node` build → `nginx`, proxying
  `/api` to the backend). Both new compose services live under a `webapp`
  profile, so `make up`/`test`/`demo` are unaffected. `make dashboard`
  brings the whole stack up; host ports are configurable
  (`BACKEND_PORT`/`FRONTEND_PORT`).
- A `frontend` CI job (`typecheck`/`lint`/`test`/`build` via `npm ci`),
  matching the existing per-package CI jobs on the Python side.

### Fixed along the way (not hidden — see `docs/BUILD_PLAN.md` for detail)

- The Makefile's own `typecheck` target was still missing `backend` in its
  mypy invocation, even though pre-commit and CI already had it — the same
  category of "component exists but isn't checked everywhere" gap found
  twice already in Stage 7.
- A cross-test pollution bug in the frontend's Vitest setup: `globals:
  false` meant Testing Library's own `afterEach(cleanup)` auto-registration
  never ran, so renders from earlier tests in the same file stayed mounted.
- `jsdom@30`'s `undici` dependency requires Node ≥22 and fails outright on
  Node 20 (`webidl.util.markAsUncloneable is not a function`) —
  `@testing-library/jest-dom@7.0.1` has the same requirement, and `6.10.0`
  is a broken release per its own npm deprecation notice. Pinned
  `jsdom@27.4.0` and `@testing-library/jest-dom@6.9.1` instead.

### Known, deliberate gaps (tracked, not silently dropped)

- The dashboard has no authentication and no rate limiting — local/demo
  scope only, stated plainly in the README, not discovered later.

See the README's ["Dashboard"](README.md#dashboard) section and
`docs/BUILD_PLAN.md`'s Stage 7 working notes for full context.

## [1.0.1] — 2026-08-27

Reproducibility hardening, requested as a direct follow-up to `v1.0.0`.

### Added

- **`requirements-lock.txt`** — hash-verified lock of the entire installed
  dependency tree (direct and transitive), generated via `pip-tools`
  (`make lock`). `pyproject.toml`'s `==` pins cover this project's own
  direct dependencies exactly, but left transitive dependencies free to
  resolve differently over time; the lock file closes that gap. `make
  install` and every CI job now install via `pip install --require-hashes`
  against the lock, not `pip install -e ".[dev]"` directly.
- **Postgres pinned to a specific image digest**
  (`postgres@sha256:c1b3783309b6499c795eed7c20135a1a4d25cae1b575c3d52c6f536129a1b109`,
  PostgreSQL 16.15) in both `docker-compose.yml` and CI's `test` job,
  replacing the floating `postgres:16` tag.
- `pre-commit` and `pip-tools` themselves are now part of the locked `dev`
  extra, rather than a separate unlocked `pip install` step.

### Verified

- A hash-verified install from the lock file, in a completely fresh venv,
  followed by `pip check`, `mypy --strict`, and the full 130-test suite —
  all passing identically to the pre-existing (unlocked) environment.
- `make lint`/`typecheck`/`security`/`test`/`demo`, re-run against the
  rebuilt, locked `.venv` and the digest-pinned Postgres.

## [1.0.0] — 2026-08-27

First tagged release. A complete, tested, one-command-demoable pipeline
from four raw instrument export formats to a queryable, versioned,
auditable dataset, with a real cross-instrument analysis and an
orchestration layer that retries, alerts, and never corrupts prior state on
a task failure.

### Added

- **Connectors** for plate reader, HPLC, flow cytometry (text-export
  format), and qPCR raw exports — each with documented malformed-input
  behavior and a dead-letter path that never crashes a batch or drops a row
  silently.
- **`schema/harmonized_record_v1.json`** — one versioned JSON Schema all
  four connectors write into, with a shared envelope and a structurally
  discriminated payload per connector. Immutable and additive-only from
  here forward ([ADR 0001](docs/adr/0001-record-schema-versioning.md)).
- **Postgres + Parquet loading** (`pipeline/load.py`) with full lineage
  (source file, schema version, ingestion run), idempotent upserts (a
  re-loaded file never duplicates rows), and a two-phase transaction so a
  crash mid-load leaves a durable audit trail instead of vanishing.
- **Cross-instrument join** (`analysis/cross_instrument_join.py`) — plate
  reader × qPCR by well, with an explicit unmatched report in both
  directions, not a silent inner join.
- **Orchestration** (`pipeline/dag.py`) — a framework-agnostic DAG engine
  (dependency ordering, exponential-backoff retries, alerting exactly once
  per ultimately-failed task, no cascade into unrelated tasks). Not
  Airflow — see [ADR 0003](docs/adr/0003-airflow-dependency-scope.md) for
  why, backed by a reproduced dependency-breakage incident, not a
  hypothetical concern.
- **Failure alerting** (`pipeline/alerting.py`) and **data-freshness
  checks** (`pipeline/freshness.py`).
- **`pipeline/reports/data_quality.py`** — a generated (never hand-edited)
  Markdown report: per-connector completeness, dead-letter rate, outlier
  detection, join match rates, and ingestion-run history.
- **`scripts/generate_sample_data.py`** — deterministic synthetic exports
  for all four connectors, including deliberately malformed rows and a
  deliberate cross-instrument mismatch, so the demo never needs real or
  proprietary instrument data.
- **`Makefile`** (`install`, `up`/`down`, `lint`, `typecheck`, `test`,
  `security`, `demo`, `clean`) and a **CI workflow** (lint, typecheck, a
  dependency vulnerability scan, and the full test suite against a live
  Postgres service).
- **CLI** (`python -m pipeline migrate|load|run`) and
  `python -m pipeline.reports.data_quality`.

### Fixed along the way (not hidden — see `docs/BUILD_PLAN.md` for detail)

- CI's `typecheck` job had been failing since the `pydantic.mypy` plugin
  was added, because it never installed `pydantic` itself.
- `pip install -e ".[dev]"` silently installed zero dev tools before the
  matching `[project.optional-dependencies]` extra was added (only a
  `[dependency-groups]` entry existed).
- `analysis.cross_instrument_join`'s join crashed with a Polars
  `SchemaError` on a genuinely empty, `Null`-typed side loaded fresh from
  Postgres.
- Two `pip-audit`-flagged CVEs (`pytest==8.4.1`, and four in an
  implicitly-bundled `setuptools==65.5.0`) — patched and re-verified clean.

### Known, deliberate gaps (tracked, not silently dropped)

- Lineage traces a loaded row to its exact source file and schema version,
  not to a numeric source row number — no connector's harmonized output
  carries one through today.
- The cross-instrument join's `run_date`-only scoping can't distinguish two
  different plates run on the same day.
- `pipeline/dag.py` has no live orchestrator wired up by design (see ADR
  0003); a production deployment still needs an adapter layer.

See the README's ["Known, deliberate gaps"](README.md#known-deliberate-gaps)
section and `docs/BUILD_PLAN.md`'s working notes for full context on each.
