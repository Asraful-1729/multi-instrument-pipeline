# BUILD_PLAN.md — Multi-Instrument Ingestion & Harmonization Pipeline

Read only the stage/task you're told to work on. Do not load the whole file
into a build session unless explicitly asked to plan.

Status legend: `[ ]` not started · `[~]` in progress · `[x]` done (with note)

---

## Stage 0 — Repo & Infra Scaffolding
**Goal:** a clean, reproducible foundation before any pipeline code is written.

- [x] `0.1` Repo skeleton per AGENTS.md directory structure — created all dirs from AGENTS.md incl. `data/raw/` (gitignored, `.gitkeep` tracked) and `__init__.py` in each package; verified by `tests/test_scaffold.py`
- [x] `0.2` `docker-compose.yml` — Postgres 16 service, healthcheck, named volume — `pg_isready` healthcheck, `pgdata` named volume, creds from `.env` (`POSTGRES_PASSWORD` required, fails fast if unset); `docker compose config` validates
- [x] `0.3` `pyproject.toml` — pinned deps, ruff + mypy strict config, pytest config — all deps pinned to exact versions; mypy `strict = true` passes on empty packages; ruff + pytest + coverage (fail_under=85) configured; `pytest --cov` green (2 passed)
- [x] `0.4` Pre-commit hooks: ruff, mypy, pytest (fast subset), no-secrets check — ruff check+format, mypy strict, pytest fast subset (`-m "not integration"`), no-secrets via `detect-secrets audit --stats` (read-only, avoids baseline mutation); `pre-commit run --all-files` passes
- [x] `0.5` `.env.example` documenting every required env var (no real values) — `POSTGRES_USER`, `POSTGRES_PASSWORD`, `POSTGRES_DB`, `POSTGRES_PORT`, `DATABASE_URL`, `RAW_DATA_DIR`, `TRANSFORM_VERSION`; placeholder allowlisted in `.secrets.baseline`
- [x] `0.6` CI workflow (GitHub Actions): lint → typecheck → test → coverage gate — three jobs (lint, typecheck, test+Postgres service); coverage via `pytest --cov` + codecov upload
- [x] `0.7` `docs/adr/0001-record-schema-versioning.md` — ADR explaining why
      schema versions are immutable and additive-only — immutable + additive-only policy; `transform_version` on every record enables lineage and migration; breaking changes require new version + re-harmonization from raw

**Acceptance criteria:** `docker compose up` brings up Postgres cleanly;
`pre-commit run --all-files` passes on an empty repo; CI runs green on a
trivial commit.

---

## Stage 1 — Instrument Connectors
**Goal:** parse 4 structurally different raw formats into one documented schema.
One task = one connector. Do not start the next until the current one's tests pass.

- [x] `1.1` `connectors/plate_reader/` — parser for CSV export
  - Input: sample plate-reader CSV (well ID, absorbance, wavelength, timestamp)
  - Extract: instrument, run_date, operator (if present), method
  - Malformed row → dead-letter, not a crash
  - Test cases: happy path, missing operator field, malformed timestamp,
    empty file, duplicate well IDs
  - Note: 10 tests, 100% coverage, mypy strict + ruff clean. Polars reads empty CSV fields as `None` (not `""`), handled via `_cell_str()` helper. `schema_map.py` defines `DEFAULTS` and `FIELD_MAP`; parser uses `DEFAULTS` for operator/method/instrument fallbacks.
- [x] `1.2` `connectors/hplc/` — parser for HPLC report file
  - Handle vendor-specific header/footer noise before the data table
  - Test cases: happy path, truncated report, unexpected column order
  - Note: 9 tests, 94% coverage, mypy strict + ruff clean. Column-order-agnostic via `_find_table_header()` returning `(index, tokens)` tuple and `col_index` dict. Footer lines (non-numeric) silently skipped via `_is_numeric()` heuristic. Truncated report (header, zero data rows) yields a single dead-letter sentinel.
- [x] `1.3` `connectors/flow_cytometry/` — parser for FCS-style export
  - Extract channel metadata alongside event data
  - Test cases: happy path, missing channel metadata block
  - Note: 11 tests, 94% coverage, mypy strict + ruff clean. Column-order-agnostic via `col_index` dict. Channel metadata block parsed via `## Channels` marker + `Channel: <name>` + indented attribute lines. Footer detection same as HPLC. Sample FCS 2.0 files (data1.fcs, 3FITC_4PE_004.fcs) downloaded to `data/raw/flow_cytometry/` for reference.
- [x] `1.4` `connectors/qpcr/` — parser for qPCR CSV output
  - Extract: sample ID, Ct value, target, run metadata
  - Test cases: happy path, no-amplification (null Ct) rows, plate-layout mismatch
  - Note: 13 tests, 97% coverage, mypy strict + ruff clean. Null Ct (no amplification) stored as null float. Plate-layout mismatch (empty well_position with present sample_id) flagged in dead-letter but record still emitted. run_date falls back to timestamp date, then file mtime.

**Acceptance criteria per connector:** ≥85% test coverage, mypy strict clean,
docstring states exact input assumptions, malformed-input behavior verified
by test (not just implemented).

---

## Stage 2 — Harmonized Schema
**Goal:** one schema all four connectors write into, versioned from day one.

- [ ] `2.1` `schema/harmonized_record_v1.json` — finalize after all 4 connectors
      exist, so the schema reflects real extracted fields, not guesses
- [ ] `2.2` `connectors/*/schema_map.py` — explicit field-mapping module per
      connector (raw field → harmonized field), not inline dict literals
- [ ] `2.3` `docs/schema_decisions.md` — document every non-obvious mapping
      choice (e.g., "operator defaults to 'unknown' when absent, not null,
      because X downstream query assumes non-null")

**Acceptance criteria:** schema validates against a sample record from every
connector; schema doc explains every field's provenance.

---

## Stage 3 — Load & Audit Trail
**Goal:** harmonized data lands in a queryable store with full lineage.

- [ ] `3.1` `pipeline/load.py` — writes harmonized records to Postgres
      (queryable metadata) and Parquet (bulk data), transactionally per batch
- [ ] `3.2` Lineage table: every harmonized record row linked to
      `source_file`, `transform_version`, `ingested_at`, `run_id`
- [ ] `3.3` Idempotency: re-running load on the same source file does not
      duplicate records (upsert or dedupe key on source_file + row hash)
- [ ] `3.4` Dead-letter table for records that failed parsing/harmonization,
      queryable, with the original raw fragment preserved

**Acceptance criteria:** re-running the loader twice on the same input
produces no duplicates; a query can trace any harmonized row back to its
exact source file and byte offset or row number.

---

## Stage 4 — Cross-Instrument Analysis
**Goal:** prove harmonization enables something, not just tidies data.

- [ ] `4.1` `analysis/cross_instrument_join.py` — join plate_reader and qpcr
      results by sample ID, output a combined analysis-ready table
- [ ] `4.2` Test with intentionally mismatched sample IDs across instruments
      to confirm the join reports unmatched records rather than dropping
      them silently

**Acceptance criteria:** join output includes an explicit "unmatched" report,
not just the inner-join result.

---

## Stage 5 — Orchestration & Reliability
**Goal:** an operated system, not a one-time script — this is the retainer story.

- [ ] `5.1` `pipeline/dag.py` — Airflow DAG chaining connectors → load → analysis
- [ ] `5.2` Retry policy per task (exponential backoff, max 3 attempts)
- [ ] `5.3` `pipeline/alerting.py` — failure notification (Slack webhook or
      equivalent) on task failure, includes which file/record caused it
- [ ] `5.4` Data-freshness check: DAG fails loudly if expected source data
      hasn't arrived within SLA window
- [ ] `5.5` Chaos test: intentionally feed one malformed instrument export
      mid-run and confirm the DAG fails that task gracefully, alerts, and
      does not corrupt already-loaded data

**Acceptance criteria:** injected failure is caught, alerted, and does not
cascade; dashboard/log clearly shows mean-time-to-detect for a broken source.

---

## Stage 6 — Client-Facing Packaging
**Goal:** this is what actually gets shown to a prospective client.

- [ ] `6.1` `README.md` — problem framed in buyer language (see portfolio doc
      framing), architecture diagram, how to run locally end-to-end
- [ ] `6.2` `docs/data_quality_report.md` — generated report showing
      completeness/outlier stats on a full pipeline run
- [ ] `6.3` Redact/anonymize any real-looking sample data before it's public;
      confirm no proprietary or non-redistributable format specs are checked in
- [ ] `6.4` Tag release `v1.0.0`; changelog entry

**Acceptance criteria:** a technical reviewer with no prior context can clone
the repo, run one command, and see the full pipeline execute against sample data.

---

## Working notes (append here as tasks complete)
_(one line per completed task: what was built, assumptions made, anything the
next stage needs to know)_

- 0.1–0.3 (2026-08-23): scaffolding only, no connector/pipeline code. Assumptions: Postgres creds via `.env` (`.env.example` provided, `.env` gitignored); package layout uses `__init__.py` files so `mypy --strict` and `pytest` resolve imports without a venv; `psycopg[binary]` pinned for local dev (swap to plain `psycopg` + libpq in CI if needed). Stage 1 note: `pyproject.toml` pins python `>=3.11,<3.12` — dev box has 3.12, so run checks via a 3.11 venv or `uv` before treating tool output as final.
- 0.4–0.6 (2026-08-23): pre-commit hooks (ruff, mypy strict, pytest fast, no-secrets), `.env.example`, GitHub Actions CI (lint/typecheck/test+Postgres). Note: `detect-secrets scan --baseline` mutates the baseline file (adds `generated_at`), so the no-secrets hook uses `detect-secrets audit --stats` (read-only) instead. CI uses Python 3.11 to match the `pyproject.toml` pin.
- 0.7 (2026-08-23): ADR 0001 — schema versions are immutable and additive-only. `transform_version` on every record enables lineage. Breaking changes require a new version file + re-harmonization from raw; old versions are never deleted.
