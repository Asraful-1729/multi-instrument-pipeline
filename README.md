# Multi-Instrument Ingestion & Harmonization Pipeline

A lab runs a plate reader, an HPLC, a flow cytometer, and a qPCR
instrument. Each one exports data in its own format, on its own schedule,
with its own idea of what a "well," a "run," or a missing value means. If
you've ever had to answer "which sample IDs disagree between the plate
reader and the qPCR run" by opening four spreadsheets and eyeballing it,
this is the problem this repo solves.

## What breaks today without this

- **No shared schema.** Four instruments, four ad-hoc export formats. Every
  cross-instrument question (does this qPCR result correspond to this
  plate-reader well?) is a manual, one-off spreadsheet exercise, redone
  every time.
- **No audit trail.** When a number in a report looks wrong six months
  later, there's no way to trace it back to the exact source file, the
  exact row, or the exact version of whatever transform produced it.
- **Silent data loss.** A malformed row (a typo'd Ct value, a missing well
  ID) either crashes an import script or gets silently dropped — either
  way, nobody finds out until the results downstream don't add up.
- **Re-running an import is scary.** Did that file already get loaded?
  Running it again "just in case" risks duplicating rows nobody notices
  until an aggregate looks double the size it should be.
- **Nobody finds out when a run doesn't happen.** If an instrument's export
  doesn't land in the shared drive one day, there's no automatic signal —
  someone has to notice its absence.

## What this pipeline guarantees instead

- **One harmonized schema** ([`schema/harmonized_record_v1.json`](schema/harmonized_record_v1.json)),
  versioned and immutable once shipped
  ([ADR 0001](docs/adr/0001-record-schema-versioning.md)), that all four
  connectors write into.
- **Full lineage.** Every loaded row traces back to its exact source file,
  the schema version that produced it, and the ingestion run that loaded
  it — queryable SQL (`ingestion_runs`, `dead_letters`), not log-file
  archaeology.
- **Malformed data is never silent.** Every connector routes a bad row to a
  dead-letter table with a stated reason, and keeps processing the rest of
  the file. Nothing crashes a whole batch over one bad row; nothing
  vanishes without a trace either.
- **Re-running is always safe.** Loading is idempotent — the same source
  file loaded twice produces the same rows, not double.
- **Failures are caught and reported, not discovered downstream.** A
  data-freshness check fails loudly if an instrument's expected export
  hasn't arrived; a failed ingestion task retries with backoff, then
  alerts, without corrupting whatever else already loaded successfully in
  the same run.
- **Cross-instrument analysis is a real, tested join**
  ([`analysis/cross_instrument_join.py`](analysis/cross_instrument_join.py)),
  not a spreadsheet VLOOKUP — with an explicit report of what *didn't*
  match on each side, not just the rows that did.

## Architecture

```mermaid
flowchart LR
    subgraph raw["Raw instrument exports"]
        pr_raw["plate reader CSV"]
        hplc_raw["HPLC report"]
        flow_raw["flow cytometry export"]
        qpcr_raw["qPCR CSV"]
    end

    subgraph connectors["Connectors (connectors/*)"]
        pr_c["plate_reader parser"]
        hplc_c["hplc parser"]
        flow_c["flow_cytometry parser"]
        qpcr_c["qpcr parser"]
    end

    pr_raw --> pr_c
    hplc_raw --> hplc_c
    flow_raw --> flow_c
    qpcr_raw --> qpcr_c

    dead["dead_letters\n(malformed rows, reason recorded)"]
    pr_c -.-> dead
    hplc_c -.-> dead
    flow_c -.-> dead
    qpcr_c -.-> dead

    schema["harmonized_record_v1.json\n(one schema, versioned)"]
    pr_c --> schema
    hplc_c --> schema
    flow_c --> schema
    qpcr_c --> schema

    load["pipeline.load\n(idempotent upsert, full lineage)"]
    schema --> load

    pg[("Postgres\nqueryable metadata + audit trail")]
    parquet[("Parquet\nbulk data")]
    load --> pg
    load --> parquet

    join["analysis.cross_instrument_join\n(plate_reader x qpcr, unmatched report)"]
    pg --> join

    report["pipeline.reports.data_quality\n(completeness, outliers, match rate)"]
    join --> report
    pg --> report

    dag["pipeline.dag\n(freshness check, retries + backoff, alerting)"]
    dag -.orchestrates.-> connectors
    dag -.orchestrates.-> load
    dag -.orchestrates.-> join
```

Every box above is real, tested code — not aspirational architecture. See
[`docs/BUILD_PLAN.md`](docs/BUILD_PLAN.md) for the full task-by-task build
history, including the gaps that were found and either fixed or explicitly
flagged as follow-up work along the way.

## Run it yourself

Requirements: Python 3.11, Docker (for Postgres), `make`.

```bash
git clone <this-repo>
cd multi-instrument_raw_data
cp .env.example .env          # edit POSTGRES_PASSWORD before anything else
make install                  # creates .venv, installs deps + pre-commit
make demo                     # resets Postgres, generates synthetic data,
                               # runs the full pipeline, prints the report
```

`make install` installs from [`requirements-lock.txt`](requirements-lock.txt),
not directly from `pyproject.toml`'s `==` pins: those pin this project's own
dependencies exactly, but leave *transitive* dependencies free to resolve
differently over time. The lock file, hash-verified on install (`pip`
refuses anything whose downloaded file doesn't match the pinned hash), pins
the entire installed tree. Regenerate it after changing `pyproject.toml`'s
dependencies with `make lock`. Postgres is pinned to a specific image
digest in `docker-compose.yml` (not the floating `16` tag) for the same
reason.

`make demo` needs no real instrument data — it generates its own
deterministic, synthetic exports for all four connectors
([`scripts/generate_sample_data.py`](scripts/generate_sample_data.py)),
including deliberately malformed rows and a deliberately mismatched
cross-instrument case, so the dead-letter and unmatched-report machinery
has something real to show on every run. Re-running `make demo` starts
from a clean Postgres volume each time, so the output is reproducible, not
cumulative noise from a growing local database.

Other useful targets: `make up`/`make down` (just the Postgres container),
`make lint`, `make typecheck`, `make test` (the full suite, including
integration tests against live Postgres), `make clean` (wipe local demo
state — nothing version-controlled is touched).

## Dashboard

A web dashboard (FastAPI backend + React/TypeScript/Vite frontend, see
`backend/` and `frontend/`) visualizes what `make demo` prints as Markdown,
and can trigger the same actions from the browser: apply migrations,
generate sample data, run the pipeline, and reset all demo data.

```bash
make dashboard   # http://localhost:8080 (backend directly: :8000)
```

Requires Docker only — the frontend is built inside its own container, so
no local Node install is needed just to run it (Node 20+ is only needed
for local frontend development; see `frontend/README.md`). Both services
run under a `webapp` Compose profile, so this is entirely opt-in: plain
`docker compose up`/`make up`/`make test`/`make demo` never build or start
them. If `8000`/`8080` are already taken, override with
`BACKEND_PORT=8123 FRONTEND_PORT=8181 make dashboard`.

**No authentication.** Same local/demo scope as the rest of this project
(see "Known, deliberate gaps" below) — anyone who can reach the port can
trigger a full data reset. Don't expose this beyond localhost/a trusted
network as-is.

Once running, the CLI works directly too:

```bash
python -m pipeline migrate                          # apply schema migrations
python -m pipeline load plate_reader <path/to/file>  # load one file
python -m pipeline run                               # run the full DAG
python -m pipeline.reports.data_quality              # regenerate the report
```

## Design decisions

Every non-obvious choice is written down where it was made, not just in
this README:

- [ADR 0001](docs/adr/0001-record-schema-versioning.md) — schema versions
  are immutable and additive-only.
- [ADR 0002](docs/adr/0002-migration-tooling.md) — plain SQL migrations,
  not Alembic.
- [ADR 0003](docs/adr/0003-airflow-dependency-scope.md) — why this pipeline
  does *not* depend on Airflow, despite the original stack plan naming it:
  installing it, via its own official constraints file, into this
  project's real dependency set broke `pydantic` outright. Verified by
  actually doing it, not assumed.
- [`docs/schema_decisions.md`](docs/schema_decisions.md) — field-by-field
  provenance for the harmonized schema, and the cross-instrument join's
  key decision (`well_id == well_position`, not a shared `sample_id` — one
  doesn't exist).

## Known, deliberate gaps

Flagged here rather than discovered by a reviewer later:

- Lineage traces a loaded row back to its exact source file and schema
  version, but not to a numeric source row number — no connector's output
  carries one through today. Closing it is a schema v2 field addition
  (see `pipeline/load.py`'s module docstring).
- The cross-instrument join's `run_date`-only scoping can't distinguish two
  different plates run on the same day; there's no batch/plate identifier
  in the schema yet.
- `pipeline/dag.py` is a framework-agnostic orchestration engine (retries,
  backoff, alerting, dependency ordering), not a live scheduler — see ADR
  0003 for why, and for what wiring it into a real orchestrator later
  would take.
- The dashboard (`backend/`, `frontend/`) has no authentication and no
  rate limiting — anyone who can reach it can trigger a full data reset.
  Stated plainly above, not discovered by opening a port scanner.
