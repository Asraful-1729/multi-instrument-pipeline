# SESSION_STATE.md — Compact state (update on every compaction)

## Objective
Complete pipeline per `docs/BUILD_PLAN.md`. Stages 0–1 done. Next: Stage 2 (Harmonized Schema).

## Environment
- Repo: `/home/storage/jonaid/projects/multi-instrument_raw_data`
- Python 3.11 venv: `.venv/` in repo root (dev box default python is 3.12; pyproject pins `>=3.11,<3.12`). Create with `python3.11 -m venv .venv && .venv/bin/pip install -e ".[dev]"`.
- pre-commit 4.6.2; detect-secrets 1.5.0
- Git: `main`, latest commit `4664a25`
- Build agent: Claude Code (previously opencode + local llama.cpp model; that setup has been removed — `opencode.json` deleted, `.pre-commit-config.yaml` now points at the repo-local `.venv` instead of an external scratch-dir venv).

## Completed
- **0.1–0.7**: skeleton, docker-compose (PG16), pyproject (pinned deps, mypy strict, ruff, cov fail_under=85), pre-commit, .env.example, CI (3 jobs), ADR 0001.
- **1.1** `connectors/plate_reader/` — CSV parser, 10 tests, 100% cov. Commits `b678628`, `d33717c`, `2d115a9`.
- **1.2** `connectors/hplc/` — report parser, 9 tests, 94% cov. Commit `b0fb74c`.
- **1.3** `connectors/flow_cytometry/` — FCS-style parser + channel metadata, 11 tests, 94% cov. Commit `ed668cb`. Sample FCS files in `data/raw/flow_cytometry/`.
- **1.4** `connectors/qpcr/` — CSV parser, 13 tests, 97% cov. Commit `94833ed`.
- Full suite: 45 tests, 95.67% cov.

## Key Decisions / Gotchas
- Polars empty CSV → `None`; `_cell_str()` normalizes.
- ADR 0001: schema immutable, additive-only; `transform_version` on every record.
- Malformed rows → dead-letter with reason; never crash, never drop silently.
- Every record: `source_file`, `instrument`, `run_date`, `operator`, `method`, `transform_version`, `ingested_at`.
- Pre-commit mypy/pytest hooks point at 3.11 venv (system is 3.12).
- `transform_version` from `TRANSFORM_VERSION` env, default `"1"`.
- `ingested_at` UTC ISO 8601.
- HPLC/Flow: column-order-agnostic (`col_index` dict); footer = line with < max_col-1 numeric tokens.
- Flow: `## Channels` marker block for channel metadata.
- `detect-secrets scan --baseline` mutates; use `audit --stats` (read-only).

## Next Steps
1. Stage 2: `schema/harmonized_record_v1.json` (JSON Schema for all 4 connectors).
2. Tasks 2.2–2.3: verify schema_map modules; `docs/schema_decisions.md`.

## Relevant Files
- `connectors/{plate_reader,hplc,flow_cytometry,qpcr}/{parser.py,schema_map.py}`
- `tests/connectors/{plate_reader,hplc,flow_cytometry,qpcr}/test_parser.py`
- `docs/BUILD_PLAN.md` — 1.1–1.4 checked off
- `docs/adr/0001-record-schema-versioning.md`
- `pyproject.toml`, `.pre-commit-config.yaml`, `.github/workflows/ci.yml`, `AGENTS.md`
