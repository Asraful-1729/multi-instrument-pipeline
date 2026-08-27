# AGENTS.md — Multi-Instrument Ingestion & Harmonization Pipeline

Commercial deliverable. Client-facing quality bar, not a demo. Treat every file as
something a skeptical R&D-IT reviewer will read.

## Stack (pinned)
Python 3.11 · Polars (primary) / pandas (only where a library forces it) ·
Postgres 16 (metadata + queryable store; `docker-compose.yml` pins a
specific image digest, not the floating `16` tag) · Parquet on object
storage (bulk data) · pytest · ruff + mypy (strict) · Docker Compose (local
infra)

**Dashboard (Stage 7):** FastAPI + uvicorn (`backend/`) · React + TypeScript
+ Vite (`frontend/`) · Vitest + Testing Library. Both compose services live
under the `webapp` profile (`make dashboard`) — optional, no auth, local/
demo scope only, same as the rest of this project.

**Reproducibility:** `pyproject.toml`'s `==` pins cover this project's
direct dependencies; `requirements-lock.txt` (generated via `make lock`,
installed via `make install`) hash-pins the entire transitive tree on top
of that. Never hand-edit the lock file — regenerate it after any
`pyproject.toml` dependency change.

**Orchestration:** not Airflow. `apache-airflow==2.9.3`, installed per its
own official constraints file, was evaluated and rejected — it forces
`typing-extensions` down to a version that breaks this project's actual
`pydantic`/`pydantic-core` install with a hard `ImportError`, confirmed by
actually installing it. `pipeline/dag.py` is instead a framework-agnostic
task graph (retries, exponential backoff, dependency ordering, failure
alerting) with no orchestration runtime dependency. See
`docs/adr/0003-airflow-dependency-scope.md`.

## Directory structure (do not restructure without updating this file)
```
connectors/<instrument>/{parser.py, schema_map.py}
schema/harmonized_record_v{N}.json
pipeline/{load.py, dag.py, alerting.py}
analysis/
backend/ (FastAPI dashboard API — routes/, schemas.py, deps.py)
frontend/ (React/TS/Vite dashboard SPA — src/components/, api.ts, types.ts)
tests/ (mirrors source tree 1:1; frontend has its own *.test.tsx alongside components)
docs/adr/ (architecture decision records)
BUILD_PLAN.md
```

## Non-negotiable engineering standards
- **Type hints on every function signature.** mypy strict must pass — no `Any`
  escape hatches without a comment explaining why.
- **No bare `except:`.** Catch specific exceptions; every catch either handles,
  re-raises with context, or logs and routes to dead-letter — never silently swallows.
- **No hardcoded paths, credentials, or magic constants.** Config via `.env` +
  `pydantic-settings`. Secrets never touch git — check `.gitignore` before any commit.
- **Every parser function has a docstring** stating: input format assumptions,
  what happens on malformed input, and what fields are extracted.
- **No untested code path.** New function → new test in the same session. Target
  ≥85% coverage on `connectors/` and `pipeline/` (run `pytest --cov`).
- **Structured logging only** (`structlog` or equivalent) — no bare `print()`.
  Every log line for a processed record includes `source_file` and `run_id`.

## Data integrity rules (this is the product, not a formality)
- Every harmonized record MUST carry: `source_file`, `instrument`, `run_date`,
  `operator` (if present in source), `transform_version`, `ingested_at`.
- Never mutate raw input files. Raw stays immutable in `data/raw/`; all
  transforms are pure functions producing new artifacts.
- Malformed records go to a dead-letter table/log with the reason — never
  dropped silently, never crash the whole batch.
- Any change to `schema/harmonized_record_v*.json` is a new version, never an
  in-place edit. Old versions stay for lineage.

## Git / commit conventions
- Conventional commits: `feat:`, `fix:`, `test:`, `docs:`, `refactor:`.
- One logical change per commit. No "wip" or "misc fixes" commits.
- Every commit that touches `connectors/` or `schema/` must include or update
  a test in the same commit.

## Session discipline (build agent: Claude Code)
- One task from `BUILD_PLAN.md` per commit. Do not touch files outside that
  task's stated scope in the same commit.
- Claude Code's context budget is large enough to read `BUILD_PLAN.md` and
  `AGENTS.md` in full when planning — do so. The discipline that matters is
  in the commit boundary and the checkbox/note below, not in avoiding reads.
- At the end of a task: check off the item in `BUILD_PLAN.md`, add a one-line
  implementation note (assumptions made, format quirks found), and commit.
- No machine-specific absolute paths in any tracked file (pre-commit hook
  entries, scripts, configs). If a hook needs an interpreter, point it at a
  repo-relative venv (`.venv/`), never a scratch directory outside the repo.

## Definition of done (every task)
1. Code has type hints, passes `mypy --strict` and `ruff check`.
2. Tests exist and pass (`pytest`), coverage target met.
3. Docstrings explain input assumptions and failure behavior.
4. No secrets, no bare excepts, no prints, no raw-file mutation.
5. `BUILD_PLAN.md` checkbox updated with a one-line note.
