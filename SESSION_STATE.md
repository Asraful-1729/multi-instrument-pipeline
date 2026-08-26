# SESSION_STATE.md — Compact state (update on every compaction)

## Objective
Complete pipeline per `docs/BUILD_PLAN.md`. Stages 0–2 done. Next: Stage 3 (Load & Audit Trail).

## Environment
- Repo: `/home/storage/jonaid/projects/multi-instrument_raw_data`
- Python 3.11 venv: `.venv/` in repo root (dev box default python is 3.12; pyproject pins `>=3.11,<3.12`). Create with `python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"`.
- pre-commit 4.6.2; detect-secrets 1.5.0
- Git: `main`, latest commit `aed26df`
- Build agent: Claude Code (previously opencode + local llama.cpp model; that setup has been removed — `opencode.json` deleted, `.pre-commit-config.yaml` now points at the repo-local `.venv` instead of an external scratch-dir venv).

## Completed
- **0.1–0.7**: skeleton, docker-compose (PG16), pyproject (pinned deps, mypy strict, ruff, cov fail_under=85), pre-commit, .env.example, CI (3 jobs), ADR 0001.
- **0.8–0.9** (2026-08-26): fixed CI's dev-deps install (added `[project.optional-dependencies].dev` — `[dependency-groups]` alone meant `pip install -e ".[dev]"` silently installed no dev tools), removed opencode local-model tooling, repointed pre-commit at repo-local `.venv/`.
- **1.1** `connectors/plate_reader/` — CSV parser, 10 tests, 100% cov. Commits `b678628`, `d33717c`, `2d115a9`.
- **1.2** `connectors/hplc/` — report parser, 9 tests, 94% cov. Commit `b0fb74c`.
- **1.3** `connectors/flow_cytometry/` — FCS-style (plain-text, not binary FCS) parser + channel metadata, 11 tests, 94% cov. Commit `ed668cb`. Sample binary FCS files in `data/raw/flow_cytometry/` are unused reference material, not read by the connector — flagged for removal in Stage 6.
- **1.4** `connectors/qpcr/` — CSV parser, 13 tests, 97% cov. Commit `94833ed`.
- **2.1–2.4** (2026-08-26): `schema/harmonized_record_v1.json` (envelope + 4 payload `$defs`, `oneOf` discriminated structurally, not by the free-text `instrument` field), `tests/schema/test_harmonized_schema.py` (8 tests incl. negative cases), `tests/schema/test_schema_map_sync.py` (4 parametrized tests, schema_map ↔ schema field-set diff), `docs/schema_decisions.md`. Added deps `jsonschema==4.26.0` (runtime) + `types-jsonschema==4.26.0.20260518` (dev).
- Full suite: 57 tests, 95.67% cov.

## Key Decisions / Gotchas
- Polars empty CSV → `None`; `_cell_str()` normalizes.
- ADR 0001: schema immutable, additive-only; `transform_version` on every record.
- Malformed rows → dead-letter with reason; never crash, never drop silently.
- Every record: `source_file`, `instrument`, `run_date`, `operator`, `method`, `transform_version`, `ingested_at`.
- `transform_version` from `TRANSFORM_VERSION` env, default `"1"`.
- `ingested_at` UTC ISO 8601.
- HPLC/Flow: column-order-agnostic (`col_index` dict); footer = line with < max_col-1 numeric tokens.
- Flow: `## Channels` marker block for channel metadata.
- `detect-secrets scan --baseline` mutates; use `audit --stats` (read-only).
- `instrument` is free text (source file can override it) — NOT usable as a schema discriminator. The 4 connectors' payload field sets are structurally disjoint instead; schema `oneOf` discriminates on that.
- `plate_reader` has no `sample_id`, only `well_id`. Stage 4's join must key on `well_id == qpcr.well_position` (scoped to run_date/instrument), not `sample_id` — see `docs/schema_decisions.md`.
- `run_date`/`timestamp` are schema-unconstrained strings on purpose: some connectors pass a raw source column through unvalidated, so a strict date/date-time format would reject records the connectors themselves already accept.

## Next Steps
1. Stage 3: `db/migrations/` (harmonized_records, ingestion_runs, dead_letters tables), `pipeline/load.py`, row-hash idempotent upsert.
2. Stage 4 (later): resolve `4.1`'s join-key decision (well_id ↔ well_position) before writing `analysis/cross_instrument_join.py`.

## Relevant Files
- `connectors/{plate_reader,hplc,flow_cytometry,qpcr}/{parser.py,schema_map.py}`
- `tests/connectors/{plate_reader,hplc,flow_cytometry,qpcr}/test_parser.py`
- `schema/harmonized_record_v1.json`
- `tests/schema/{test_harmonized_schema.py,test_schema_map_sync.py}`
- `docs/schema_decisions.md`
- `docs/BUILD_PLAN.md` — Stages 0–2 checked off
- `docs/adr/0001-record-schema-versioning.md`
- `pyproject.toml`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `AGENTS.md`
