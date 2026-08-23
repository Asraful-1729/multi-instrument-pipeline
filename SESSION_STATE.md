# SESSION_STATE.md — Compact session state (update on every compaction)

## Objective
Complete multi-instrument ingestion pipeline per `docs/BUILD_PLAN.md`. Stage 0 done. Stage 1 in progress.

## Current Task
Task 1.4 complete and committed. All Stage 1 connectors (1.1–1.4) done. Next: Stage 2 — Harmonized Schema.

## Environment
- Repo: `/home/storage/jonaid/projects/multi-instrument_raw_data`
- Python 3.11 venv: `/home/storage/jonaid/build-tmp/opencode/venv311/` (dev box is 3.12; pyproject pins `>=3.11,<3.12`)
- pre-commit 4.6.2; detect-secrets 1.5.0
- Git: `main` branch, latest commit `94833ed` (qPCR parser)

## Completed
- **0.1–0.7**: Repo skeleton, docker-compose (Postgres 16), pyproject.toml (pinned deps, mypy strict, ruff, pytest cov fail_under=85), pre-commit hooks, .env.example, CI workflow (3 jobs), ADR 0001 (immutable additive-only schema versioning). All checked off in BUILD_PLAN.md.
- **1.1 (committed)**:
  - `connectors/plate_reader/parser.py` — `parse_plate_reader_csv()`, `ParseResult`, `DeadLetter` dataclasses, `_cell_str()` (Polars None→""), `_parse_timestamp()`, `_transform_version()`, `_ingested_at()`. Uses `DEFAULTS` from schema_map.
  - `connectors/plate_reader/schema_map.py` — `FIELD_MAP` (raw→harmonized), `DEFAULTS` (operator/method/instrument fallbacks).
  - `tests/connectors/plate_reader/test_parser.py` — 10 tests: happy path, missing operator, malformed rows→dead-letter, empty file, header-only, duplicate well IDs, missing file, missing columns, run_date derivation, empty well_id.
  - All green: 10/10 tests, 100% coverage, mypy strict clean, ruff clean, pre-commit all 10 hooks pass.
  - Commits: `b678628` (initial), `d33717c` (pre-commit venv fix), `2d115a9` (transform_version + ingested_at).
- **1.2 (committed)**:
  - `connectors/hplc/parser.py` — `parse_hplc_report()`, `ParseResult`, `DeadLetter` dataclasses, `_extract_metadata()`, `_find_table_header()` (returns `(index, tokens)` tuple), `_parse_float()`, `_is_numeric()`. Column-order-agnostic via `col_index` dict. Footer detection: lines with < max_col-1 numeric tokens are silently skipped (vendor noise). Truncated report (header, zero data rows) yields single dead-letter sentinel.
  - `connectors/hplc/schema_map.py` — `REQUIRED_COLUMNS` frozenset, `FIELD_MAP` (Peak→peak_number, RetTime→retention_time, Area→area, Area%→area_percent, Height→height), `DEFAULTS` (operator/method/instrument).
  - `tests/connectors/hplc/test_parser.py` — 9 tests: happy path, truncated report, unexpected column order, malformed rows→dead-letter, empty file, no header, missing file, missing metadata→defaults, non-numeric data field→dead-letter.
  - All green: 9/9 tests, 94% coverage, mypy strict clean, ruff clean.
  - Commit: `b0fb74c`.
- **1.3 (committed)**:
  - `connectors/flow_cytometry/parser.py` — `parse_flow_cytometry_export()`, `ParseResult` (records, dead_letters, channels, source_file), `DeadLetter` dataclasses, `_extract_metadata()`, `_parse_channels()` (## Channels marker + Channel: <name> + indented attribute lines), `_find_table_header()`, `_parse_float()`, `_is_numeric()`. Column-order-agnostic via `col_index` dict. Footer detection same as HPLC.
  - `connectors/flow_cytometry/schema_map.py` — `REQUIRED_COLUMNS` frozenset `{"Event", "FSC-A", "SSC-A", "FITC-A"}`, `FIELD_MAP` (Event→event_number, FSC-A→fsc_a, SSC-A→ssc_a, FITC-A→fitc_a), `DEFAULTS` (operator/method/instrument).
  - `tests/connectors/flow_cytometry/test_parser.py` — 11 tests: happy path, channel metadata extracted, missing channel block, truncated export, malformed rows→dead-letter, unexpected column order, empty file, no header, missing file, missing metadata→defaults, non-numeric data field→dead-letter.
  - All green: 11/11 tests, 94% coverage, mypy strict clean, ruff clean.
  - Commit: `ed668cb`.
  - Sample FCS 2.0 files downloaded to `data/raw/flow_cytometry/`: `data1.fcs` (216 KB), `3FITC_4PE_004.fcs` (758 KB) from FlowIO GitHub repo.
- **1.4 (committed)**:
  - `connectors/qpcr/parser.py` — `parse_qpcr_csv()`, `ParseResult`, `DeadLetter` dataclasses, `_cell_str()`, `_parse_ct()` (empty→None for no amplification), `_parse_timestamp()`, `_transform_version()`, `_ingested_at()`. Null Ct stored as null float. Plate-layout mismatch (empty well_position with present sample_id) flagged in dead-letter but record still emitted. run_date fallback chain: column → timestamp date → file mtime.
  - `connectors/qpcr/schema_map.py` — `REQUIRED_COLUMNS` frozenset `{"sample_id", "ct", "target"}`, `FIELD_MAP` (ct→ct_value), `DEFAULTS` (operator/method/instrument).
  - `tests/connectors/qpcr/test_parser.py` — 13 tests: happy path, null Ct (no amplification), missing sample_id, missing target, non-numeric Ct, plate-layout mismatch, empty file, header-only, missing required column, file not found, defaults when optional columns absent, run_date from timestamp, transform_version from env.
  - All green: 13/13 tests, 97% coverage, mypy strict clean, ruff clean.
  - Commit: `94833ed`.

## Key Decisions / Gotchas
- Polars reads empty CSV fields as `None`, not `""` → `_cell_str()` normalizes before validation.
- `detect-secrets scan --baseline` mutates baseline; no-secrets hook uses `detect-secrets audit --stats` (read-only).
- ADR 0001: schema versions immutable + additive-only; `transform_version` on every record; breaking changes = new version + re-harmonize from raw.
- Malformed rows → dead-letter with reason, never crash batch, never drop silently.
- Every record carries: `source_file`, `instrument`, `run_date`, `operator`, `method`, `transform_version`, `ingested_at`.
- Pre-commit mypy/pytest hooks point at the 3.11 venv explicitly (system python is 3.12, numpy stubs use 3.12+ syntax).
- `transform_version` read from `TRANSFORM_VERSION` env var, defaults to `"1"`.
- `ingested_at` is UTC ISO 8601 at parse time.
- HPLC/Flow footer detection: `_is_numeric()` heuristic — a line with < max_col-1 numeric tokens is vendor footer, silently skipped.
- HPLC/Flow parsers are column-order-agnostic: `_find_table_header()` returns `(index, tokens)` tuple; parser builds `col_index` dict.
- Flow cytometry channel metadata: `## Channels` marker block with `Channel: <name>` lines and indented `<key>: <value>` attribute lines.
- SearXNG search service is down; direct GitHub webfetch for FCS standard repo failed (404s). FlowIO repo (`whitews/FlowIO`) worked for sample FCS files.

## Next Steps
1. Stage 2 — Harmonized Schema: `schema/harmonized_record_v1.json` (JSON Schema for all four connectors).
2. Consider whether downloaded FCS binary files should be used as integration test fixtures (they are binary FCS format, not the text export format the parser handles).

## Relevant Files
- `connectors/plate_reader/parser.py` — CSV parser (committed)
- `connectors/plate_reader/schema_map.py` — field mapping + defaults (committed)
- `tests/connectors/plate_reader/test_parser.py` — 10 tests (committed)
- `connectors/hplc/parser.py` — HPLC parser (committed)
- `connectors/hplc/schema_map.py` — HPLC field mapping + defaults (committed)
- `tests/connectors/hplc/test_parser.py` — 9 tests (committed)
- `connectors/flow_cytometry/parser.py` — FCS-style parser (committed)
- `connectors/flow_cytometry/schema_map.py` — FCS field mapping + defaults (committed)
- `tests/connectors/flow_cytometry/test_parser.py` — 11 tests (committed)
- `data/raw/flow_cytometry/data1.fcs` — sample FCS 2.0 file (216 KB)
- `data/raw/flow_cytometry/3FITC_4PE_004.fcs` — sample FCS 2.0 file (758 KB)
- `connectors/qpcr/parser.py` — qPCR CSV parser (committed)
- `connectors/qpcr/schema_map.py` — qPCR field mapping + defaults (committed)
- `tests/connectors/qpcr/test_parser.py` — 13 tests (committed)
- `docs/BUILD_PLAN.md` — tasks 1.1, 1.2, 1.3, 1.4 checked off (committed)
- `docs/adr/0001-record-schema-versioning.md` — ADR (committed)
- `pyproject.toml` — pinned deps, ruff/mypy/pytest config
- `.pre-commit-config.yaml` — pre-commit hooks (mypy/pytest point at 3.11 venv)
- `.github/workflows/ci.yml` — CI (lint, typecheck, test+Postgres)
- `AGENTS.md` — engineering standards, directory structure
