# SESSION_STATE.md — Compact session state (update on every compaction)

## Objective
Complete multi-instrument ingestion pipeline per `docs/BUILD_PLAN.md`. Stage 0 done. Stage 1 in progress.

## Current Task
`1.1` `connectors/plate_reader/` — parser for CSV export. Code + tests written, all checks pass, BUILD_PLAN.md checked off. **Needs commit.**

## Environment
- Repo: `/home/storage/jonaid/projects/multi-instrument_raw_data`
- Python 3.11 venv: `/home/storage/jonaid/build-tmp/opencode/venv311/` (dev box is 3.12; pyproject pins `>=3.11,<3.12`)
- pre-commit 4.6.2; detect-secrets 1.5.0
- Git: `main` branch, latest commit `089864e` (CI + 0.4–0.6) + ADR 0001 commit

## Completed
- **0.1–0.7**: Repo skeleton, docker-compose (Postgres 16), pyproject.toml (pinned deps, mypy strict, ruff, pytest cov fail_under=85), pre-commit hooks, .env.example, CI workflow (3 jobs), ADR 0001 (immutable additive-only schema versioning). All checked off in BUILD_PLAN.md.
- **1.1 (code done, uncommitted)**:
  - `connectors/plate_reader/parser.py` — `parse_plate_reader_csv()`, `ParseResult`, `DeadLetter` dataclasses, `_cell_str()` (Polars None→""), `_parse_timestamp()`. Uses `DEFAULTS` from schema_map.
  - `connectors/plate_reader/schema_map.py` — `FIELD_MAP` (raw→harmonized), `DEFAULTS` (operator/method/instrument fallbacks).
  - `tests/connectors/plate_reader/test_parser.py` — 10 tests: happy path, missing operator, malformed rows→dead-letter, empty file, header-only, duplicate well IDs, missing file, missing columns, run_date derivation, empty well_id.
  - All green: 12/12 tests, 100% coverage, mypy strict clean, ruff clean.

## Key Decisions / Gotchas
- Polars reads empty CSV fields as `None`, not `""` → `_cell_str()` normalizes before validation.
- `detect-secrets scan --baseline` mutates baseline; no-secrets hook uses `detect-secrets audit --stats` (read-only).
- ADR 0001: schema versions immutable + additive-only; `transform_version` on every record; breaking changes = new version + re-harmonize from raw.
- Malformed rows → dead-letter with reason, never crash batch, never drop silently.
- Every record carries: `source_file`, `instrument`, `run_date`, `operator`, `transform_version`, `ingested_at`.

## Next Steps
1. **Commit task 1.1** (parser.py, schema_map.py, tests/, BUILD_PLAN.md).
2. Task `1.2`: `connectors/hplc/` — HPLC report parser (vendor header/footer noise, truncated report, unexpected column order).
3. Task `1.3`: `connectors/flow_cytometry/` — FCS-style export (channel metadata + event data).
4. Task `1.4`: `connectors/qpcr/` — qPCR CSV (sample ID, Ct, target, run metadata; null Ct rows).

## Relevant Files
- `connectors/plate_reader/parser.py` — CSV parser (uncommitted)
- `connectors/plate_reader/schema_map.py` — field mapping + defaults (uncommitted)
- `tests/connectors/plate_reader/test_parser.py` — 10 tests (uncommitted)
- `docs/BUILD_PLAN.md` — task 1.1 checked off (uncommitted)
- `docs/adr/0001-record-schema-versioning.md` — ADR (committed)
- `pyproject.toml` — pinned deps, ruff/mypy/pytest config
- `.github/workflows/ci.yml` — CI (lint, typecheck, test+Postgres)
- `AGENTS.md` — engineering standards, directory structure
