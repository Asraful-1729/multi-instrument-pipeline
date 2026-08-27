# BUILD_PLAN.md — Multi-Instrument Ingestion & Harmonization Pipeline

**Build agent: Claude Code.** This plan previously targeted a 32k-context local
model (opencode + llama.cpp); that setup has been removed (`opencode.json`
deleted, pre-commit now uses a repo-local `.venv`). Claude Code's context
budget is much larger, so the old "never read anything beyond your one task"
rule is gone. What's kept, because it produces a clean and reviewable history
— itself part of what a client-facing portfolio repo is selling — is the
discipline: **one task, one commit, checkbox + note on completion**, and no
silent restructuring of `AGENTS.md`'s directory contract. Read the whole file
when planning; scope each individual commit to the task at hand.

Status legend: `[ ]` not started · `[~]` in progress · `[x]` done (with note)

---

## What "industrial grade" means for this repo

A prospective client (or a technical reviewer standing in for one) should be
able to clone this repo and, in one command, watch four structurally
different instrument export formats become one queryable, lineage-tracked,
idempotent dataset — with every failure mode (malformed row, missing file,
mismatched join key, re-run of the same input) handled visibly instead of
silently. Concretely, before `v1.0.0` is tagged, all of the following must be
true simultaneously, not just true for the stage that introduced them:

- `pre-commit run --all-files` and the full CI workflow are green on `main`.
- `pytest --cov` holds ≥85% branch coverage on `connectors/`, `pipeline/`,
  `analysis/`.
- No hardcoded absolute paths, credentials, or machine-specific state
  anywhere in a tracked file (this was violated once already — see `0.9`).
- Every non-obvious decision has an ADR or a `docs/schema_decisions.md`
  entry; nothing is "just how the code happens to work."
- Every harmonized record traces back to an exact source file, row, and
  schema version. Every malformed record is dead-lettered with a reason,
  never dropped, never a crash.
- Re-running ingestion on the same input is a no-op (no duplicate rows).
- A single documented command (`make demo` — added in Stage 6) runs the
  entire pipeline end-to-end against bundled synthetic sample data, no real
  or proprietary instrument files required.

---

## Stage 0 — Repo & Infra Scaffolding — **done**
**Goal:** a clean, reproducible foundation before any pipeline code is written.

- [x] `0.1`–`0.7` — see `git log` (`e87ca34`..`5c881b2`) and working notes
      below for full detail. Repo skeleton, `docker-compose.yml` (Postgres
      16), `pyproject.toml` (pinned deps, mypy strict, ruff, coverage gate),
      pre-commit hooks, `.env.example`, CI workflow, ADR 0001 (schema
      versioning policy).
- [x] `0.8` Fix broken dev-dependency install — `pyproject.toml` declared
      dev tools (`pytest`, `mypy`, `ruff`, `pytest-cov`) only under
      `[dependency-groups]`, not `[project.optional-dependencies]`. CI's
      `pip install -e ".[dev]"` step therefore silently installed *zero* dev
      tools (`pip` just warns `does not provide the extra 'dev'` and moves
      on) — the `test` job would fail at `pytest: command not found` on the
      next real CI run. Fixed by adding a matching
      `[project.optional-dependencies].dev` (kept `[dependency-groups]` too,
      for PEP 735-aware tooling). Verified in a scratch venv: `pip install -e
      ".[dev]"` now installs pytest/mypy/ruff. Also ran `ruff format .` — 9
      files had drifted from the formatter (never caught because this bug
      meant `ruff format --check` in CI never actually ran against installed
      tools either). Full local check now green: ruff check, ruff format
      --check, mypy --strict, pytest --cov (45 passed, 96% coverage).
- [x] `0.9` Remove local-model tooling — deleted `opencode.json`.
      `.pre-commit-config.yaml`'s `mypy-strict` and `pytest-fast` hooks
      pointed at `/home/storage/jonaid/build-tmp/opencode/venv311/...`, an
      absolute path outside the repo, tied to one machine and one prior
      agent's scratch directory — would break for any other clone or CI
      runner using `language: system` hooks. Repointed both at `.venv/`
      (repo-local, created via `python3.11 -m venv .venv && .venv/bin/pip
      install -e ".[dev]"`); `pre-commit run --all-files` verified green
      against it.

**Acceptance criteria:** `docker compose up` brings up Postgres cleanly;
`pre-commit run --all-files` passes from a fresh `.venv` with no
machine-specific paths; CI runs green on a trivial commit.

---

## Stage 1 — Instrument Connectors — **done**
**Goal:** parse 4 structurally different raw formats into one documented schema.

- [x] `1.1` `connectors/plate_reader/` — CSV parser. 10 tests, 100% coverage.
      Extracts: `instrument`, `run_date`, `operator`, `method`, `well_id`,
      `absorbance`, `wavelength`, `timestamp`. No `sample_id` — plate-reader
      exports are keyed by well, not sample (relevant for Stage 4's join).
- [x] `1.2` `connectors/hplc/` — fixed-width report parser, column-order
      agnostic. 9 tests, 94% coverage. Extracts: `peak_number`,
      `retention_time`, `area`, `area_percent`, `height` + shared metadata.
- [x] `1.3` `connectors/flow_cytometry/` — FCS-*style* (plain-text) export
      parser + channel metadata block. 11 tests, 94% coverage. Extracts:
      `event_number`, `fsc_a`, `ssc_a`, `fitc_a` + a `channels` list.
      **Note:** the parser handles a plain-text FCS-style export, not the
      binary FCS 2.0/3.0 format. The two `.fcs` binary sample files in
      `data/raw/flow_cytometry/` are reference material only — they are not
      read by this parser and are not exercised by any test. Before this
      goes in front of a client, either (a) rename the connector/docs to be
      explicit it's a *text export* format some instrument software emits
      alongside binary FCS, or (b) add real binary FCS support. Track the
      decision in `docs/schema_decisions.md` (Stage 2) — do not let a
      reviewer discover the mismatch themselves.
- [x] `1.4` `connectors/qpcr/` — CSV parser. 13 tests, 97% coverage.
      Extracts: `sample_id`, `ct_value` (nullable — no-amplification is
      valid, not an error), `target`, `well_position`.
- [x] `2.2` (pulled forward) — every connector already ships an explicit
      `schema_map.py` (`FIELD_MAP` + `DEFAULTS`), not inline dict literals.
      Stage 2 only needs to *verify* these stay in sync with the harmonized
      schema, not build them from scratch.

**Full suite:** 45 tests, 95.67% branch coverage (96% after `0.8`'s
formatting fix).

**Acceptance criteria per connector:** ≥85% test coverage, mypy strict clean,
docstring states exact input assumptions, malformed-input behavior verified
by test (not just implemented). All four met.

---

## Stage 2 — Harmonized Schema — **done**
**Goal:** one versioned, machine-checkable contract that every connector's
output actually satisfies — not four parsers that happen to use similar
field names.

- [x] `2.1` `schema/harmonized_record_v1.json` — JSON Schema (2020-12) with a
      shared `envelope` `$def` (the 7 AGENTS.md-mandated fields) combined via
      `allOf` with a `oneOf` over four payload `$defs`, one per connector.
      Note: discriminator is **structural**, not `instrument`-based — see
      `docs/schema_decisions.md` for why `instrument` can't be used as a
      `oneOf` `const` discriminator (it's free text a source file can
      override). `ct_value` is `["number", "null"]` per plan.
- [x] `2.2` `tests/schema/test_harmonized_schema.py` — 8 tests: one happy-path
      validation per connector (plus a dedicated qPCR null-`ct_value` case),
      and 3 negative tests (missing envelope field, no matching payload,
      wrong-typed `ct_value`) proving the schema actually rejects bad
      records, not just accepts good ones. Added `jsonschema==4.26.0` to
      `pyproject.toml` dependencies (runtime, not just dev — Stage 3's
      loader will validate before persisting) and pinned
      `types-jsonschema==4.26.0.20260518` for mypy strict.
- [x] `2.3` `tests/schema/test_schema_map_sync.py` — parametrized test per
      connector: reconstructs the harmonized field set from
      `FIELD_MAP.values() | DEFAULTS.keys() | {source_file,
      transform_version, ingested_at, run_date}` and asserts it equals the
      schema's `envelope | payload` property set. Verified by hand that the
      formula reproduces each connector's actual emitted field set exactly,
      and that deliberately dropping a field from either side fails the test
      (it has teeth, not just tautologically true from shared authorship).
- [x] `2.4` `docs/schema_decisions.md` — provenance table for every field
      plus four dedicated sections: the discriminator decision, why
      `run_date`/`timestamp` are intentionally format-unconstrained (some
      connectors pass a raw source column through unvalidated — constraining
      the schema would reject records the connectors themselves already
      accept), the flow-cytometry text-vs-binary-FCS naming/scope decision
      (resolved: keep it a text-export connector, drop the unused binary
      `.fcs` reference files in Stage 6), and the plate_reader-has-no-
      `sample_id` fact Stage 4's `4.1` must resolve before writing join code.

**Acceptance criteria:** a sample record from every connector validates
against `harmonized_record_v1.json`; `test_schema_map_sync.py` passes for all
four connectors; `docs/schema_decisions.md` explains every field's
provenance and every deliberately-asymmetric default.

---

## Stage 3 — Load & Audit Trail — **done (one gap flagged, see `3.5`)**
**Goal:** harmonized data lands in a queryable store with full lineage, and
re-running ingestion is provably safe.

- [x] `3.1` `db/migrations/0001_init.sql` — plain SQL, applied via
      `pipeline/db.py:apply_migrations()` (decided against Alembic — see
      `docs/adr/0002-migration-tooling.md`: no ORM anywhere else in the
      codebase, and hand-written numbered files structurally enforce the
      same immutable/additive-only discipline as ADR 0001). One table per
      connector (`plate_reader_records`, `hplc_records`,
      `flow_cytometry_records`, `qpcr_records`), not one wide
      `harmonized_records` table — the four payloads are structurally
      disjoint (per `2.1`'s discriminator decision), so a single table would
      need ~13 nullable instrument-specific columns. Plus `ingestion_runs`
      and a shared `dead_letters` table (uniform shape works fine there —
      it's diagnostic data, not typed payload). Each `*_records` table has
      `UNIQUE (source_file, row_hash)` for `3.3`. `apply_migrations()`
      tracks applied files in a bootstrap `schema_migrations` table;
      verified idempotent (second call is a no-op) and verified it actually
      executes a never-before-seen file, not just the no-op path (both by
      test, against live Postgres via `docker compose up`).
- [x] `3.2` `pipeline/load.py:load_parse_result()` — writes harmonized
      records to Postgres and Parquet (one file per run under
      `data/processed/<connector>/<run_id>.parquet` — Parquet has no
      efficient in-place append, so one-file-per-batch beats a single
      mutable file; downstream consumers glob a connector's directory to
      reconstruct history). One `run_id` (UUID) per invocation, propagated
      onto every row and every log line. Two-phase transaction: the
      `ingestion_runs` row is inserted and committed as `'running'` *before*
      any record is loaded, so a crash mid-load leaves a durable audit
      trail instead of the run vanishing with a rolled-back transaction; on
      any exception the records/dead-letters transaction rolls back and the
      run is marked `'failed'` in a fresh transaction. Parquet write happens
      strictly after the Postgres commit — documented tradeoff: Postgres is
      the lineage source of truth, Parquet is a derived, regenerable bulk
      copy.
- [x] `3.3` Idempotency: `row_hash` = sha256 of the harmonized record's
      content, **excluding `ingested_at`** (which changes on every parse of
      identical source data, and would otherwise defeat idempotency by
      hashing differently every run). Upsert via `ON CONFLICT (source_file,
      row_hash) DO NOTHING` (chose `DO NOTHING` over `DO UPDATE` — a
      duplicate load means "nothing changed," not "something to overwrite").
      Verified by test: loading the same `ParseResult` twice leaves exactly
      the pre-existing row count in the DB, not double.
- [x] `3.4` `pipeline/cli.py` + `pipeline/__main__.py` — real entrypoint:
      `python -m pipeline migrate` and `python -m pipeline load <connector>
      <path>` (added an explicit `<connector>` argument, not just `<path>`
      as originally phrased — several connectors' raw formats are plain
      text with no reliable auto-detectable signature, so guessing would be
      exactly the kind of silent-failure risk AGENTS.md rules out).
      Structlog throughout, `source_file`/`connector` bound at the CLI
      boundary and `run_id` bound inside `pipeline.load` once a run starts.
      A broad `except Exception` at the CLI boundary is deliberate (logs
      with `.exception()`, returns exit code 1) — not a silent swallow, the
      process still signals failure, and `pipeline.load` already recorded
      the failed run before the exception reached here. Verified
      end-to-end by a subprocess test that actually runs `python -m
      pipeline migrate` (not just calling `main()` in-process) — coverage
      tooling can't instrument that subprocess, so `pipeline/__main__.py`
      shows 0% in the coverage report despite being genuinely exercised;
      that's a coverage.py limitation, not an untested path.
- [x] `3.5` Lineage query test — **partial, gap flagged, not glossed over**:
      a harmonized row traces back to its exact `source_file`,
      `transform_version`, and `run_id` (test:
      `test_lineage_query_traces_record_to_source_file_and_transform_version`).
      It does **not** trace back to an "original row number" as this task's
      text originally asked: only dead-lettered rows carry `row_number`
      today (each connector's `DeadLetter` dataclass) — a successfully
      parsed record's dict never included one. Closing that gap means
      adding `row_number` to every harmonized record across all four
      connectors, which is a schema v1 field addition; per ADR 0001 that's
      a v2 change, not a quiet in-place edit made mid-Stage-3. Left as an
      explicit follow-up rather than silently declared done.

**Acceptance criteria:** re-running the loader twice on the same input
produces zero duplicate rows (proven by test, not asserted in prose) — **met**.
A query can trace any harmonized row back to its exact source file and
transform_version — **met**; back to an original row number — **not met for
successfully-loaded rows**, only for dead-lettered ones (see `3.5`'s
checkbox note; tracked as a follow-up, not silently dropped).
`dead_letters` is queryable SQL, not a Python object that vanishes when the
process exits — **met**.

---

## Stage 4 — Cross-Instrument Analysis — **done**
**Goal:** prove harmonization enables something real, not just tidies data.

- [x] `4.1` **Resolved before writing code**, per `docs/schema_decisions.md`
      ("`plate_reader` has no `sample_id` — Stage 4's join key (decided)"):
      join on `plate_reader.well_id == qpcr.well_position`, scoped to
      matching `run_date` only — **not** `instrument` as an earlier draft of
      that note imprecisely said. `instrument` can't be part of the join
      condition: the two connectors' `instrument` fields identify two
      different physical devices and can never be equal to each other.
      Caught and corrected this imprecision while finalizing the decision,
      rather than carrying it into the code. Known, documented limitation:
      `run_date` alone can't distinguish two different plates run the same
      day — the harmonized schema has no batch/plate identifier; flagged as
      a v2 schema candidate, not solved here.
- [x] `4.2` `analysis/cross_instrument_join.py:join_plate_reader_qpcr()` —
      pure-Polars join (no DB dependency for the join logic itself, so
      `4.4`'s tests run in the fast/non-integration subset) producing one
      `matched` table. Also `load_plate_reader_records()` /
      `load_qpcr_records()` to pull real loaded data from Postgres for
      actual use (verified end-to-end in
      `tests/analysis/test_cross_instrument_join_integration.py`: connector
      parse → `pipeline.load` → this join, against live Postgres).
- [x] `4.3` `JoinResult` carries `unmatched_plate_reader` and
      `unmatched_qpcr` as separate DataFrames alongside `matched`, not
      merged into it. Implemented via Polars' `how="anti"` join.
- [x] `4.4` `tests/analysis/test_cross_instrument_join.py` (10 tests):
      typo'd well ID, mismatched `run_date`, an empty `well_position` never
      spuriously matching, a duplicate `well_id` correctly fanning out to
      both plate-reader rows, an empty-table edge case, and more — every
      case proven by test, not just implemented.
- [x] `4.5` Two match rates on `JoinResult` — `plate_reader_match_rate` and
      `qpcr_match_rate`, **not** one combined rate, since the two inputs
      are independent tables that can have different row counts and a
      single number would be ambiguous about which side it's relative to.
      Computed from distinct input-row counts (via `with_row_index`), so a
      one-to-many fan-out (one well, several qpcr targets) doesn't inflate
      the rate past 100%.

**Acceptance criteria:** join output includes an explicit "unmatched" report
in both directions, not just the inner-join result — **met**. The join key
decision from `4.1` is documented, not implicit in the code — **met**, and
an imprecision in the original note (the `instrument` scoping) was caught
and corrected in the same pass, not left to be discovered later.

---

## Stage 5 — Orchestration & Reliability — **done**
**Goal:** an operated system, not a one-time script — this is the retainer
story a client actually pays for.

- [x] `5.1` `pipeline/dag.py` — **not an Airflow DAG.** Actually installing
      `apache-airflow==2.9.3` (per its own official constraints file — the
      only supported way) into this project's real `.venv` breaks
      `pydantic`/`pydantic-core` with a hard `ImportError` (Airflow's
      constraints force `typing-extensions==4.12.2`; `pydantic-core`
      requires `>=4.14.1`). Verified by actually installing it and watching
      the whole test suite fail to collect, not assumed from a changelog.
      Full story in `docs/adr/0003-airflow-dependency-scope.md`. Instead,
      `pipeline/dag.py` is a framework-agnostic task graph (`Task`, `Dag`
      with cycle/duplicate/unknown-dependency validation, `run_dag()`) —
      the actual orchestration *behavior* (dependency ordering, retries,
      backoff, single alert on final failure, no cascade) implemented in
      plain Python with zero new runtime dependencies, satisfying the
      task's own scope-check more thoroughly than a real-Airflow DAG would
      have (no `AIRFLOW_HOME` side-effect to manage either — a real gotcha
      found while probing: constructing even one `DAG` object writes to
      `~/airflow/logs/` unprompted).
- [x] `5.2` Every `Task` defaults to `max_attempts=3`,
      `retry_backoff_multiplier=2.0` — verified per-task (not just
      declared) by `test_every_task_has_the_documented_retry_policy`, and
      the actual backoff delay sequence verified by
      `test_run_dag_uses_exponential_backoff_delays`.
- [x] `5.3` `pipeline/alerting.py:send_failure_alert()` — generic HTTP
      webhook (Slack-compatible `{"text": ...}` payload), stdlib
      `urllib.request` rather than a new `requests`/`httpx` dependency for
      one JSON POST. **Deviation from the literal task text, documented**:
      the payload does not carry the exact `run_id` — that UUID is
      generated inside `pipeline.load.load_parse_result`'s local scope and
      isn't available at the call site that raises this alert. Instead the
      alert embeds a ready-to-run SQL query against `ingestion_runs` that
      finds the exact failed run for (connector, source_file) — arguably
      more actionable than a bare UUID, and satisfies the underlying goal
      ("doesn't have to go spelunking in logs") without adding brittle
      coupling between `pipeline.dag` and `pipeline.load`'s internals.
      Never raises (a failing alert-delivery must not mask or escalate the
      real failure it's reporting — critical for `pipeline.dag`'s
      `on_failure` hook, where a raising callback would create a second,
      confusing failure on top of the real one). Caught a real bug while
      testing: `urlopen()`
      raises `HTTPError` for any non-2xx response rather than returning an
      inspectable bad status, which made the original "check `response.status`"
      branch dead code — fixed to catch `HTTPError` specifically. 5 tests,
      100% coverage, against a real local HTTP server (not a mocked one).
- [x] `5.4` `pipeline/freshness.py:check_data_freshness()` — raises
      `DataFreshnessError` if a directory has zero files or its newest file
      exceeds the configured SLA (`DATA_FRESHNESS_SLA_HOURS`, default 24h).
      Plain, Airflow-independent function — directly unit-testable (7 tests,
      100% coverage, deterministic via `os.utime`) without any orchestration
      machinery; `pipeline.dag` wires it into a task.
- [x] `5.5` `tests/pipeline/test_dag.py::test_chaos_one_connectors_malformed_file_does_not_corrupt_others`
      (live Postgres): a plate_reader file and a qpcr file missing its
      required `ct` column run through the real pipeline DAG together.
      Verified: `ingest_qpcr` fails gracefully after exhausting its 3
      attempts; alerted exactly once; `cross_instrument_join` is skipped
      (not run against incomplete data) rather than crashing the whole run;
      `ingest_plate_reader` succeeds independently and its row is intact
      afterward — proven by querying Postgres, not asserted in prose. A
      second test
      (`test_chaos_retry_after_fixing_the_file_succeeds_without_duplicating`)
      fixes the file and re-runs the *entire* DAG from scratch, confirming
      Stage 3's idempotency carries the recovery story all the way
      through: the plate_reader row is still exactly one row, not
      duplicated by the second run.

**Acceptance criteria:** injected failure is caught, alerted, and does not
cascade or corrupt prior state — **met**, proven against live Postgres, not
just asserted. The chosen level of orchestration fidelity is a documented
decision, not an accident of what was easiest to run — **met**, and the
decision (no Airflow dependency at all, not "DAG-structure test vs. full
scheduler" as originally framed) is stronger than what the task text
anticipated, backed by a reproduced, concrete dependency-breakage incident
rather than a hypothetical concern.

---

## Stage 6 — Client-Facing Packaging — **done**
**Goal:** this is what actually gets shown to a prospective client — the
one-command demo, the doc a non-engineer skims, the receipts that it's real.

- [x] `6.1` `scripts/generate_sample_data.py` — deterministic (hardcoded
      content, no RNG, no current-date/time — byte-identical output on
      every run) synthetic exports for all four connectors, verified
      against every connector's *real* parser, not just written and
      assumed correct: exact expected record/dead-letter counts and reasons
      are asserted in `tests/scripts/test_generate_sample_data.py`, so a
      future connector change that would silently break `make demo` gets
      caught. Every connector has at least one dead-lettered row. Removed
      the two unused binary `.fcs` reference files from
      `data/raw/flow_cytometry/` per the `1.3`/`2.4` decision (they were
      never actually committed to git — `data/raw/*` is gitignored — so
      this was a local cleanup, not a git operation). plate_reader and qpcr
      share wells A1-A6 and `run_date`, producing real cross-instrument
      matches; well A7/A8 (plate_reader-only) and H12 (qpcr-only) are the
      intentional `4.4`-style join mismatches, verified to actually produce
      non-trivial match rates and non-empty unmatched reports in both
      directions, not just implemented and hoped to work. Added `scripts`
      to the same tooling coverage as `connectors`/`pipeline`/`analysis`
      (setuptools packages, mypy `packages`, coverage `source`, ruff
      `known-first-party`) rather than leaving it unchecked.
      **Also fixed a real, verified CI bug found in the process**: CI's
      `typecheck` job has installed only bare `mypy` since Stage 3 added
      `plugins = ["pydantic.mypy"]` to `[tool.mypy]` — that plugin needs
      `pydantic` importable in mypy's own environment, so every CI run of
      that job since commit `ebc232e` has been failing with `Error
      importing plugin "pydantic.mypy": No module named 'pydantic'`.
      Reproduced in an isolated venv exactly matching CI's steps, fixed by
      installing `-e ".[dev]"` (matching the `test` job) instead of just
      `mypy`, and re-verified the fix in the same isolated venv.
- [x] `6.2` `Makefile`: `install`, `up`/`down` (docker compose, `--wait` for
      the healthcheck), `lint`, `typecheck`, `test` (depends on `up` — the
      full suite needs live Postgres for its `integration`-marked tests),
      `demo`, `clean`. `demo` **resets the Postgres volume first**
      (`docker compose down -v && up -d --wait`) — added `typecheck` as its
      own target beyond what the task text asked for, since `lint` and
      `typecheck` are genuinely separate concerns (ruff vs. mypy) and
      `make lint` alone shouldn't silently skip type checking.
      Deliberate design decision, not an accident: this pipeline's audit
      trail is permanent by design (Stage 3), so without a reset, a second
      `make demo` run would report on the *cumulative* history of every
      past run mixed together, not that run's own data — confirmed
      empirically by actually running it twice against an unreset database
      first and watching the join match rate come out wrong (diluted by
      unrelated historical rows) before adding the reset. `demo` runs
      through `python -m pipeline run` (the real `pipeline.dag` DAG, not a
      hand-rolled sequence of individual `pipeline load` calls that would
      bypass Stage 5's orchestration layer). Verified end-to-end twice in a
      row: byte-identical `docs/data_quality_report.md` output both times,
      proving the reset genuinely makes the demo reproducible, not just
      plausible-looking once.
- [x] `6.3` `pipeline/reports/data_quality.py:render_report()` — per-connector
      records/dead-letters/dead-letter-rate/operator-known-rate,
      z-score-based outlier count on one representative numeric field per
      connector, `4.5`'s join match rates, and an ingestion-run history
      table — all queried live from Postgres, rendered as Markdown.
      `docs/data_quality_report.md` (the output) is gitignored — it's a
      snapshot of whatever's currently loaded, and committing it would go
      stale the moment anyone re-runs the demo, which is exactly what this
      task's text warns against.
      **Found and fixed a real, previously-undetected bug while writing the
      integration test**: `analysis/cross_instrument_join.py`'s
      `join_plate_reader_qpcr()` crashed with a Polars `SchemaError` when
      one side, loaded fresh from an empty Postgres table via
      `load_plate_reader_records`/`load_qpcr_records`, had `Null`-typed
      columns (no rows to infer real dtypes from) that didn't match the
      other side's real `Utf8` columns. Stage 4/5's own tests never hit
      this because they always used `.clear()` on an already-typed
      DataFrame (which preserves dtypes) or a scenario where the empty
      side's ingest task was skipped entirely before the join ran. Fixed
      by short-circuiting the join when either side has zero rows — the
      correct answer needs no join logic in that case anyway — and added a
      dedicated regression test reproducing the exact `Null`-vs-`Utf8`
      shape that used to crash. Also verified the outlier-detection
      test itself numerically before trusting it: a naive population-stdev
      z-score is contaminated by the outlier it's trying to detect, so a
      small sample with one extreme value doesn't reliably clear a 3-sigma
      threshold — confirmed the actual math with `statistics.pstdev`
      before writing the assertion, rather than guessing a "should work"
      dataset.
- [x] `6.4` `README.md` — "what breaks today without this" /
      "what this pipeline guarantees instead," paired point-by-point (no
      shared schema / silent data loss / scary re-runs / no audit trail /
      nobody notices a missing run → the five things this pipeline actually
      built to answer each one). Mermaid architecture diagram covering the
      real, tested pipeline (connectors → dead-letters/schema → load
      → Postgres+Parquet → cross-instrument join → data-quality report,
      with `pipeline.dag` orchestrating). Exact `make install && make demo`
      commands, matching what was actually run and verified in `6.2`, not
      restated from memory. Links to all three ADRs and
      `docs/schema_decisions.md` instead of restating their content, plus a
      "Known, deliberate gaps" section surfacing the three tracked
      follow-ups (row-number lineage, join's `run_date`-only scoping,
      no live orchestrator) so a reviewer finds them here first, not by
      discovering them independently.
- [x] `6.5` `pip-audit` as its own CI job (`security`) and `make security`.
      **This wasn't a no-op check-the-box addition** — running it for the
      first time against this project's actual resolved environment found
      8 real, currently-known vulnerabilities: `pytest==8.4.1`
      (`PYSEC-2026-1845`) and `setuptools==65.5.0` (4 separate CVEs,
      `PYSEC-2022-43012`/`PYSEC-2025-49`/`PYSEC-2026-1918`/`PYSEC-2026-3447`
      — bundled by plain `python -m venv`, never an explicit pin). Fixed
      both: bumped `pytest` to `9.0.3` (verified the full 130-test suite
      still passes unchanged — no breaking-change fallout from the major
      version bump) and raised the `[build-system]` `setuptools` floor to
      `>=78.1.1`. Re-ran `pip-audit` after both fixes: zero known
      vulnerabilities, confirmed clean before wiring it into CI as a
      normal (blocking) step — `pip-audit`'s own exit code already fails
      the build on any finding, no extra CI configuration needed for that.
- [x] `6.6` `CHANGELOG.md` — release notes for `v1.0.0`: what was added,
      what was found and fixed along the way (not hidden), and the three
      known, deliberate gaps. Version bumped to `1.0.0` in `pyproject.toml`.
      Tag applied once every check below was re-verified fresh, not
      assumed from earlier in the session: `make lint`, `make typecheck`,
      `make security`, `make test` (130 tests, 97.71% coverage), and
      `make demo` end-to-end one final time, all green.

**Acceptance criteria:** a technical reviewer with no prior context clones
the repo and runs `make demo`, and within a few minutes sees all four
connectors parse synthetic data, load into Postgres with full lineage, the
cross-instrument join run with an unmatched report, and a generated data
quality report — with zero real/proprietary instrument files anywhere in
the repo. **Met and verified twice in a row** (task `6.2`'s note):
byte-identical report output on consecutive clean runs.

---

## Working notes (append here as tasks complete)
_(one line per completed task: what was built, assumptions made, anything the
next stage needs to know)_

- 0.1–0.3 (2026-08-23): scaffolding only, no connector/pipeline code. Assumptions: Postgres creds via `.env` (`.env.example` provided, `.env` gitignored); package layout uses `__init__.py` files so `mypy --strict` and `pytest` resolve imports without a venv; `psycopg[binary]` pinned for local dev (swap to plain `psycopg` + libpq in CI if needed). Stage 1 note: `pyproject.toml` pins python `>=3.11,<3.12` — dev box has 3.12, so run checks via a 3.11 venv before treating tool output as final.
- 0.4–0.6 (2026-08-23): pre-commit hooks (ruff, mypy strict, pytest fast, no-secrets), `.env.example`, GitHub Actions CI (lint/typecheck/test+Postgres). Note: `detect-secrets scan --baseline` mutates the baseline file (adds `generated_at`), so the no-secrets hook uses `detect-secrets audit --stats` (read-only) instead. CI uses Python 3.11 to match the `pyproject.toml` pin.
- 0.7 (2026-08-23): ADR 0001 — schema versions are immutable and additive-only. `transform_version` on every record enables lineage. Breaking changes require a new version file + re-harmonization from raw; old versions are never deleted.
- 1.1–1.4 (2026-08-23): four connectors built (plate_reader, hplc, flow_cytometry, qpcr), 45 tests, 95.67% coverage. Every connector: dead-letter on malformed rows, never crashes, `transform_version`/`ingested_at` on every record. `schema_map.py` per connector already separates field mapping from parser logic (satisfies Stage 2 task `2.2` ahead of schedule).
- 0.8–0.9 (2026-08-26): rewrote `BUILD_PLAN.md` for Claude Code and fixed two real defects found while reading the repo end-to-end: (a) `pyproject.toml` dev deps were unreachable via `pip install -e ".[dev]"` (only declared under `[dependency-groups]`), which meant CI's test job would fail outright — added a matching `[project.optional-dependencies].dev`, verified in a clean venv; (b) `.pre-commit-config.yaml` hardcoded an absolute path into a different tool's (opencode) scratch venv — repointed at repo-local `.venv/`. Also removed `opencode.json` (local-model config, no longer relevant now that Claude Code drives this repo) and ran `ruff format .` (9 files had drifted, undetected because of defect (a)). Full check suite verified green from a fresh `.venv`: ruff check, ruff format --check, mypy --strict, pytest --cov (45 passed, 96% coverage), `pre-commit run --all-files`.
- 2.1–2.4 (2026-08-26): `schema/harmonized_record_v1.json` (envelope + 4 payload `$defs`, structural `oneOf` discriminator — `instrument` is free text, not usable as a `const` discriminator), `tests/schema/test_harmonized_schema.py` (8 tests, incl. negative cases), `tests/schema/test_schema_map_sync.py` (4 parametrized tests reconstructing each connector's field set from its `schema_map.py` and diffing against the schema), `docs/schema_decisions.md` (field provenance table + 4 decision write-ups). Added `jsonschema==4.26.0` (runtime dep — Stage 3's loader will validate before persisting) and `types-jsonschema==4.26.0.20260518` (dev, mypy strict). Full suite: 57 tests, 95.67% coverage, `pre-commit run --all-files` green. Flagged for Stage 4: `plate_reader` has no `sample_id`, only `well_id` — `4.1` must resolve the join key before any join code is written. Flagged for Stage 6: the two binary `.fcs` reference files in `data/raw/flow_cytometry/` are unused by the (text-export) connector and should be dropped when `6.1`'s synthetic-data generator lands.
- 3.1 (2026-08-26): `db/migrations/0001_init.sql` (6 tables: `ingestion_runs`, `dead_letters`, one `*_records` table per connector), `docs/adr/0002-migration-tooling.md` (plain SQL, not Alembic), `pipeline/config.py` (pydantic-settings `Settings`, finally exercising the dependency that's been unused since Stage 0), `pipeline/db.py` (`get_connection`, `apply_migrations` with a bootstrap `schema_migrations` tracking table), `tests/pipeline/conftest.py` (`pg_conn` fixture — isolation strategy: tests key off a unique `source_file` per test via `tmp_path`, no truncation needed), `tests/pipeline/test_db.py` (4 integration tests: expected tables exist, idempotent re-apply, a genuinely-new file actually gets applied and recorded, the `UNIQUE (source_file, row_hash)` constraint is real at the DB level). Added `plugins = ["pydantic.mypy"]` to `[tool.mypy]` — without it, mypy strict flags `Settings()` for a "missing" `database_url` arg it doesn't need (pydantic-settings populates it from the environment). Verified against a live `docker compose up` Postgres 16. Full suite: 61 tests, 95.99% coverage.
- 3.2–3.3, 3.5 (2026-08-26): `pipeline/load.py:load_parse_result()` — two-phase transaction (durable `'running'` row committed before any record load, so a crash never silently loses the audit trail), row-hash idempotent upsert excluding `ingested_at`, one Parquet file per run. `tests/pipeline/test_load.py` (8 tests, all against live Postgres except the one that provably doesn't need it): happy path, idempotent re-load (proves identical row count, not just "ran twice without error"), a genuine DB-constraint failure rolls back records but still durably marks the run `'failed'`, the lineage query, an empty/header-only source file loads cleanly with no Parquet file, and an unknown connector name is rejected. Used `Protocol` classes (`ParseResultLike`, `DeadLetterLike` — public, since `3.4`'s CLI needs to type its connector-dispatch table against them too) with read-only `@property` members (not plain attributes) so the four connectors' own frozen `ParseResult`/`DeadLetter` dataclasses satisfy them structurally — a plain-attribute Protocol requires a *settable* attribute, which a frozen dataclass never has; `Sequence[DeadLetterLike]` (not `list[DeadLetterLike]`) for the same reason applied to list invariance. **Gap flagged, not hidden:** full "row number" lineage traceability for successfully-loaded records isn't implemented — see `3.5`'s checkbox note; closing it is a schema v2 change, deliberately out of scope here. Full suite: 67 tests, 96.55% coverage, `pipeline/load.py` at 100%.
- 3.4 (2026-08-26): `pipeline/cli.py` (`main()`, `migrate`/`load` subcommands via `argparse`) + `pipeline/__main__.py`. `load` takes an explicit `<connector>` argument rather than inferring it from `<path>` alone — several connectors' raw formats are plain text with no reliable auto-detectable signature. `tests/pipeline/test_cli.py` (6 tests): bad connector choice (argparse exit 2), missing source file, `migrate` runs cleanly, happy-path load via the CLI, a real connector-level failure exits 1 without an uncaught traceback, and a genuine subprocess test of `python -m pipeline migrate` (proves the actual documented entrypoint works, not just the `main()` function in-process). That subprocess test means `pipeline/__main__.py` shows 0% in the coverage report — coverage.py doesn't instrument a spawned subprocess without extra `sitecustomize` wiring not worth adding for 3 lines — a tooling blind spot, not an untested path. Added `[tool.coverage.report].exclude_also` for `if __name__ == "__main__":` guards generally. **Stage 3 complete** (one flagged gap carried forward, see `3.5`). Full suite: 73 tests, 96.21% coverage.
- 4.1–4.5 (2026-08-26): finalized the `4.1` join-key decision in `docs/schema_decisions.md`, correcting an imprecision from Stage 2's version of that note (`instrument` can't be a join/scoping condition — the two connectors' `instrument` values are two different physical devices, never equal). `analysis/cross_instrument_join.py`: `join_plate_reader_qpcr()` (pure Polars, `well_id == well_position` + matching `run_date`, `how="anti"` for both unmatched directions, two independent match rates computed off distinct input rows via `with_row_index` so fan-out doesn't inflate them past 100%), plus `load_plate_reader_records()`/`load_qpcr_records()` to pull real data from Postgres. Promoted the `pg_conn` fixture from `tests/pipeline/conftest.py` to a shared `tests/conftest.py` since `tests/analysis/` needed it too (pytest conftest fixtures don't cross sibling-directory boundaries). `tests/analysis/test_cross_instrument_join.py` (10 tests, all fast/non-integration — the join logic itself has no DB dependency) + `tests/analysis/test_cross_instrument_join_integration.py` (1 test, live Postgres: real connector parse → `pipeline.load` → this join, end to end). Full suite: 84 tests, 96.39% coverage, `analysis/cross_instrument_join.py` at 100%.
- 5.1–5.5 (2026-08-27): refactored `PARSERS` (connector→parser map) out of `pipeline/cli.py` into public `pipeline/load.py`, so `pipeline/dag.py` could reuse it without a third copy. Added `pipeline/alerting.py` (`send_failure_alert`, stdlib `urllib.request`) and `pipeline/freshness.py` (`check_data_freshness`) first, each independently tested at 100% coverage. **Then actually tried installing `apache-airflow==2.9.3`** (official constraints file) into this project's real `.venv` for task `5.1` — it broke `pydantic`/`pydantic-core` with a hard `ImportError` (confirmed: Airflow's constraints pin `typing-extensions==4.12.2`; `pydantic-core` needs `>=4.14.1`), taking down the whole test suite's collection. Reverted, rebuilt `.venv` clean, documented the incident in `docs/adr/0003-airflow-dependency-scope.md`, and updated `AGENTS.md`'s stack line to match reality. Built `pipeline/dag.py` instead as a framework-agnostic task graph (`Task`/`Dag` with cycle/duplicate/unknown-dep validation, `run_dag()` — dependency-ordered execution, per-task exponential-backoff retries, exactly-once alerting on final failure, no cascade to independent tasks). `build_pipeline_dag()`/`build_pipeline_callables()`/`run_pipeline()` wire up the real 9-task pipeline (freshness → ingest per connector → cross-instrument join). `TaskExecutionError` carries the specific failing file through to the alert without coupling the generic engine to per-connector business logic. 29 new tests across `test_dag.py` (structure, retry/backoff/skip/alert-once, two live-Postgres chaos tests satisfying `5.5` literally, an end-to-end `run_pipeline()` test) — `pipeline/dag.py` at 100% coverage. Full suite: 112 tests, 97.32% coverage. **Stage 5 complete.**
- 6.1 (2026-08-27): `scripts/generate_sample_data.py` — deterministic synthetic exports for all four connectors, verified against every real parser (exact record/dead-letter counts asserted, not just "it ran"). Removed the two unused binary `.fcs` files (were never git-tracked). Added `scripts` to setuptools/mypy/coverage/ruff config alongside `connectors`/`pipeline`/`analysis`. **Found and fixed a real CI bug**: `typecheck` job installed only bare `mypy`, so every CI run since Stage 3's `plugins = ["pydantic.mypy"]` addition (commit `ebc232e`) has been failing with a plugin-import error — reproduced in an isolated venv, fixed to `pip install -e ".[dev]"` first, re-verified. 9 new tests, `scripts/generate_sample_data.py` at 100% coverage. Full suite: 121 tests, 97.45% coverage.
- 6.3 (2026-08-27): `pipeline/reports/data_quality.py:render_report()` — per-connector completeness/dead-letter-rate/outlier stats, `4.5`'s join match rates, ingestion-run history, all queried live from Postgres. `docs/data_quality_report.md` gitignored (a snapshot, not a repo fact). **Found and fixed a real bug**: the cross-instrument join crashed with a Polars `SchemaError` on an empty-but-`Null`-typed side loaded fresh from Postgres — Stage 4/5's tests never hit this exact shape. Fixed by short-circuiting the join for a zero-row side; added a regression test reproducing the exact crash. Also numerically verified the outlier-detection test's dataset with `statistics.pstdev` before trusting it — a naive small-sample z-score is contaminated by the very outlier it's supposed to catch. 6 new tests, `pipeline/reports/data_quality.py` at 100% coverage. Full suite: 128 tests, 97.68% coverage.
- 6.2 (2026-08-27): added `python -m pipeline run` (`pipeline/cli.py`) wiring the CLI to `pipeline.dag.run_pipeline()` — logs each task's outcome, exits non-zero on any task failure. 4 new tests. `Makefile` (`install`/`up`/`down`/`lint`/`typecheck`/`test`/`demo`/`clean`). `demo` resets the Postgres volume before running — confirmed necessary by actually running it twice unreset first and watching the join match rate come out diluted by prior history, then fixing it and re-verifying byte-identical report output on two consecutive clean runs. Full suite: 130 tests, 97.71% coverage. **Stage 6 acceptance criterion's core promise (clone, run one command, see the whole pipeline work) verified end-to-end, twice.**
- 6.4 (2026-08-27): `README.md` — buyer-language problem/guarantee framing, mermaid architecture diagram (every box is real, tested code, cross-checked against what's actually built), exact `make install && make demo` commands, links to all three ADRs + `docs/schema_decisions.md`, and a "Known, deliberate gaps" section listing the three tracked follow-ups up front.
- 6.5 (2026-08-27): `make security` / CI `security` job running `pip-audit`. Running it for real (not just wiring it and assuming clean) found 8 actual known vulnerabilities: `pytest==8.4.1` and 4 CVEs in a never-explicitly-pinned `setuptools==65.5.0` bundled by plain `venv` creation. Fixed: `pytest` bumped to `9.0.3` (full 130-test suite re-verified passing, no breakage from the major-version jump), `[build-system]` setuptools floor raised to `>=78.1.1`. Re-ran `pip-audit` clean before wiring into CI. Full suite still 130 tests, 97.71% coverage.
- 6.6 (2026-08-27): `CHANGELOG.md`, version bumped to `1.0.0`. Final fresh (not assumed) re-verification of everything before tagging: `make lint`, `make typecheck`, `make security` — all clean; `make test` — 130 passed, 97.71% coverage; `make demo` — full pipeline end to end against synthetic data, correct report output. **All six stages of `docs/BUILD_PLAN.md` complete. `v1.0.0` tagged.**

## Post-1.0.0 hardening

- **Reproducibility** (2026-08-27, user-requested follow-up): `pyproject.toml`'s
  `==` pins cover direct dependencies exactly, but leave transitive
  dependencies free to resolve differently over time, and
  `docker-compose.yml`/CI both used the floating `postgres:16` tag. Closed
  both gaps: added `requirements-lock.txt` (via `pip-tools`'s
  `pip-compile --generate-hashes`, `make lock` to regenerate), installed
  via `make install`/CI with `pip install --require-hashes`. Verified in a
  completely fresh venv (not just assumed from a successful compile): a
  hash-verified install, `pip check`, `mypy --strict`, and the full
  130-test suite all pass identically. Note: `pip-compile`'s own
  auto-generated header comment claims `--no-index` was used even though
  it wasn't — confirmed via `-v` that real PyPI resolution happens
  (`https://pypi.org/simple`, `Collecting <pkg> (from ...)` for every
  package) — a cosmetic pip-tools quirk in the header text, not a sign the
  lock was built offline from whatever happened to be cached.
  `docker-compose.yml` and `.github/workflows/ci.yml`'s `test` job now
  both pin `postgres@sha256:c1b3783309b6499c795eed7c20135a1a4d25cae1b575c3d52c6f536129a1b109`
  (PostgreSQL 16.15) instead of `postgres:16`. Re-verified `make lint`,
  `typecheck`, `security`, `test`, and `demo` all green against the
  rebuilt, locked `.venv` and the digest-pinned Postgres. Folded
  `pre-commit` and `pip-tools` themselves into the locked `dev` extra too
  (previously an unlocked, separate install step). `v1.0.1` tagged.

---

## Stage 7 — Web Dashboard
**Goal:** a real frontend on top of the pipeline — a dashboard that
visualizes what's already built (report, dead-letters, join, run history)
and can trigger pipeline actions (run the DAG, regenerate sample data,
reset demo state), as a first-class, tested, committed part of this repo.
New scope beyond the original Stages 0–6 (shipped as `v1.0.0`/`v1.0.1`),
requested directly by the user. Full design in the approved plan this
stage was built from.

- [x] `7.1` Refactored `pipeline/reports/data_quality.py`: split
      `collect_report_data(conn) -> ReportData` (query only) from
      `render_markdown(data) -> str` (pure formatting, no DB access).
      `render_report()` is now a one-line wrapper over both, so all 6
      pre-existing tests kept passing unchanged. This is what lets the
      backend API (`7.2`) reuse the exact same query logic the CLI's
      Markdown report already used, instead of duplicating it. 2 new
      tests: `collect_report_data`'s structured output matches known
      generated-sample-data counts exactly; `render_markdown` is proven
      pure by showing it's byte-identical to `render_report`'s live-DB
      call when fed the same collected data. Full suite: 132 tests, 97.73%
      coverage.
- [x] `7.2` `backend/` (FastAPI, `fastapi==0.141.1`/`uvicorn[standard]==0.52.4`
      runtime deps) — read-only routes: `GET /api/report`,
      `/api/ingestion-runs`, `/api/dead-letters` (filterable by connector),
      `/api/join` (summary + a bounded preview of matched/unmatched rows).
      `backend/deps.py:get_db()` mirrors `pipeline.db`'s per-call-connection
      pattern — no new pooling library. Every route is a plain `def`, not
      `async def` (psycopg is sync; Starlette runs sync routes in a thread
      pool automatically). Promoted the `clean_db` fixture from
      `tests/pipeline/reports/test_data_quality.py` to `tests/conftest.py`
      since `tests/backend/` needed it too. 9 new tests via FastAPI's real
      `TestClient` (no mocking) against live Postgres — `backend/` at 100%
      coverage. **Two things found and fixed while building this, not
      glossed over**: (1) manually verified UUID/datetime values coming
      back through Polars' `.to_dicts()` inside `dict[str, Any]`-typed
      join-preview fields actually serialize correctly through
      pydantic/FastAPI's JSON encoder before trusting it — they do; (2)
      Starlette's `TestClient` warned that plain `httpx` is deprecated in
      favor of `httpx2` — switched the dev dependency and confirmed the
      warning is gone and all tests still pass, rather than shipping a
      dependency that warns on every test run. Also caught that
      `.pre-commit-config.yaml`'s and CI's mypy invocations didn't include
      `backend` in the checked package list — pre-commit was reporting
      green without ever having typechecked the new code; fixed both.
      Lock regenerated. Full suite: 141 tests, 97.95% coverage.
- [x] `7.3` (2026-08-27) `backend/` action routes: `POST /api/actions/
      {migrate, generate-sample-data, run, reset}`. `reset` truncates all 6
      tables — a real destructive action, documented as such. Added
      `pipeline.db.ALL_DATA_TABLES` (single source of truth for the
      6-table list, replacing a copy in `tests/conftest.py` that
      duplicated one already in `data_quality.py`). Each route is a thin
      wrapper over an already-tested function (`apply_migrations`,
      `generate_sample_data.generate`, `run_pipeline`, a `TRUNCATE`).
      Manually smoke-tested end-to-end against a live uvicorn instance
      (reset → migrate → generate-sample-data → run → report) before
      writing automated tests, confirming the full cycle produces the
      exact known-correct demo numbers. Automated tests then caught two
      real bugs the manual smoke test's happy-path ordering missed: (1)
      `test_run_action` initially wrote raw data for only one of four
      connectors, so the other three's freshness checks genuinely failed
      and retried with real `time.sleep()` (no way to inject a no-op sleep
      through the HTTP action route) — fixed by using
      `generate_sample_data.generate()` to populate all four at once; (2)
      `test_reset_action` read a row count via `clean_db`'s connection
      without committing — since psycopg3 defaults to `autocommit=False`,
      this left the connection idle-in-transaction holding a lock that
      deadlocked the reset action's `TRUNCATE`, called from a separate
      connection via `get_db()`. Diagnosed by querying `pg_stat_activity`
      directly against the running container rather than guessing,
      confirmed the blocked/blocking PIDs, then fixed by committing right
      after the read. Full suite: 145 tests, 97.99% coverage.
- [x] `7.4` (2026-08-27) `frontend/` (React 19.2.8 + TypeScript 6.0.2 + Vite
      8.2.2) scaffold via `npm create vite@latest -- --template react-ts`,
      exact-pinned (no `^`/`~` ranges) to match the Python side's discipline.
      `src/types.ts` mirrors `backend/schemas.py` by hand (no shared
      codegen between the two — a backend schema change must be reflected
      here manually); `src/api.ts` is a thin `fetch` wrapper with one
      function per backend route, `ApiError` carrying the HTTP status.
      `tsconfig.app.json` gets `strict: true` (mirrors mypy `--strict`).
      Vite dev server proxies `/api` to `localhost:8000` so the SPA can use
      relative paths without CORS in dev, same as nginx will in production
      (`7.7`). Removed the template's default demo assets/styles/copy —
      `App.tsx` is a placeholder; real views land in `7.5`. `npm run
      build`/`typecheck`/`lint` all clean; Python suite untouched (145
      tests, 97.99% coverage; `pre-commit run --all-files` green).
- [x] `7.5` (2026-08-27) Frontend read views: `OverviewStats` (stat tiles +
      per-connector table), `JoinPanel` (match-rate tiles + bounded
      matched/unmatched previews), `DeadLettersTable` (connector filter),
      `RunHistoryTable` (`StatusPill` — icon + label, never color alone).
      `dataviz` skill loaded first: status colors come from its fixed,
      never-themed status palette (good/warning/critical), chart chrome
      (text/border/surface tokens) from its reference palette — not
      guessed. Each view is its own `useApi` call (a small generic
      fetch-on-deps-change hook) so no shared store is needed yet; a
      `refreshKey` prop threads through every view for `7.6`'s actions
      panel to trigger a re-fetch. 10 Vitest + Testing Library tests
      (mocked `api.ts`) covering data rendering, empty states, error
      states, and the dead-letters filter's re-fetch. `npm run
      typecheck`/`build`/`lint`/`test` all clean. Manually verified the
      real API end-to-end against a live backend + Postgres (correct
      JSON shapes, live data rendering assumptions hold, CORS works for
      a direct cross-origin call) — **no headless browser is available in
      this environment, so an actual visual click-through wasn't done
      here**; that full browser verification is task `7.9`, once Docker
      wiring exists to serve the whole stack together. Found and fixed
      two real environment issues while wiring up Vitest, not glossed
      over: `jsdom@30`'s `undici` dependency needs Node >=22 (`webidl.util
      .markAsUncloneable` doesn't exist on this Node 20 runtime) — pinned
      `jsdom@27.4.0` instead; `@testing-library/jest-dom@7.0.1` also
      requires Node >=22, and `6.10.0` is a broken release per its own
      npm deprecation notice — pinned the recommended `6.9.1`.
- [x] `7.6` (2026-08-27) `ActionsPanel`: buttons for migrate, generate
      sample data, and run pipeline call their route directly; `reset`
      instead swaps in an inline confirm/cancel row (no browser
      `window.confirm` — stays consistent with the rest of the UI and is
      trivially testable) before ever calling the destructive endpoint.
      Every action reports success/failure inline; only a successful,
      non-destructive-surprise outcome (migrate/generate/reset succeeding,
      or run actually completing — `succeeded: false` counts as a
      reportable failure, not a silent one) calls `onActionComplete`,
      which bumps `App.tsx`'s `refreshKey` so every read view (`7.5`)
      re-fetches. 4 new tests. **Caught a real cross-test pollution bug
      while writing them**: `vite.config.ts`'s `test.globals: false` means
      Testing Library's own `afterEach(cleanup)` auto-registration (it
      looks for a global `afterEach`) never ran, so renders from earlier
      tests in the same file were still mounted — a `getByRole` query
      against `Reset demo data` failed with "multiple elements found"
      because 3 renders had piled up in the same document. Fixed by
      calling `afterEach(cleanup)` explicitly in `setupTests.ts` — this
      also means the `7.5` tests were silently passing under the same
      leaked-render conditions with no ill effect only because each of
      those tests happened not to collide; worth knowing, not just
      papering over. Full frontend suite: 6 files, 14 tests, all clean;
      `typecheck`/`build`/`lint` all clean; Python suite unaffected (145
      tests, 97.99% coverage; `pre-commit run --all-files` green).
- [x] `7.7` (2026-08-27) Docker wiring: `backend/Dockerfile` (editable
      install, not a wheel — `pipeline/db.py` locates `db/migrations/`
      relative to its own file path, which only resolves correctly against
      the source-tree layout copied into the image); `frontend/Dockerfile`
      (multi-stage: `node` build → `nginx`, `nginx.conf` proxies `/api` to
      the `backend` service). Both base images (`python:3.11-slim`,
      `node:20-slim`, `nginx:1.27-alpine`) pinned to a digest, same
      reproducibility rationale as `docker-compose.yml`'s existing Postgres
      pin. `backend`/`frontend` compose services live under a `webapp`
      profile so `make up`/`test`/`demo` are provably unaffected — verified
      by actually running the full Python suite afterward (145 tests,
      97.99% coverage) rather than assuming profile scoping is enough on
      its own. `make dashboard` target; host ports configurable
      (`BACKEND_PORT`/`FRONTEND_PORT`) since `8000` collided with an
      unrelated container already running on this machine during
      verification — real evidence a hardcoded port would have been a
      genuine rough edge, not a hypothetical one. **Actually built and ran
      the whole stack**, not just the Dockerfiles in isolation: `make
      dashboard`, then exercised the complete `reset → migrate →
      generate-sample-data → run → report` action cycle through the nginx
      proxy end-to-end against real Postgres — all five calls returned
      correct data. Also added a `frontend` CI job (typecheck/lint/test/
      build via `npm ci`) — the same category of gap as `7.2`'s and `7.3`'s
      "components exist but aren't in the automated checks" findings,
      caught by inspecting CI rather than assuming Stage 7 work was already
      covered; also found and fixed the Makefile's own `typecheck` target
      still missing `backend` (pre-commit and CI already had it since
      `7.2`, the Makefile target was the one place that hadn't been
      updated). **No headless browser in this environment**, so this is
      still curl-level verification of the containerized stack, not a
      visual click-through — that remains `7.9`.
- [x] `7.8` (2026-08-27) `AGENTS.md`: stack line + directory-structure
      block updated for `backend/`/`frontend/`. `README.md`: new
      "Dashboard" section (`make dashboard`, port-override env vars, the
      "no auth" caveat stated plainly, not buried) plus a matching bullet
      in "Known, deliberate gaps". `CHANGELOG.md` `[1.1.0]` entry.
- [x] `7.9` (2026-08-27) **Flagged gap, not silently closed**: no headless
      browser is available in this environment, so a literal visual
      click-through of `make dashboard` in a real browser was not
      possible here — stated explicitly rather than claimed. What was
      actually verified instead, as a real substitute rather than "tests
      pass so it's fine": (1) `make dashboard` built and started all three
      containers healthy; (2) the complete `reset → migrate →
      generate-sample-data → run → report` action cycle was exercised for
      real, through nginx's `/api` proxy, against real Postgres, on the
      running containers (not mocked) — every call returned correct data,
      matching `scripts/generate_sample_data.py`'s known output; (3) the
      frontend's 14 component tests render the real component tree
      (React Testing Library + jsdom) against realistic mocked API
      responses shaped exactly like the live JSON just confirmed in (2).
      This is real end-to-end verification of every layer except actual
      pixels in an actual browser — that last gap is the user's to close
      by running `make dashboard` and opening `http://localhost:8080`
      themselves; flagged here rather than glossed over. Re-verified
      `make lint`/`typecheck`/`security`/`test`/`demo` all green (145
      tests, 97.99% coverage; 0 known vulnerabilities). Version bumped to
      `1.1.0` (`pyproject.toml`, `frontend/package.json`); tagged
      `v1.1.0`.

**Acceptance criteria:** `make dashboard` brings up a working dashboard
that reads real pipeline state and can trigger a real pipeline run from
the browser, with none of the existing CLI/Makefile flows disturbed.
