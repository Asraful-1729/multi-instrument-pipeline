# ADR 0003: Orchestration Without Airflow as a Dependency

**Status:** Accepted
**Date:** 2026-08-27
**Deciders:** Pipeline engineering

## Context

AGENTS.md's pinned stack named Airflow 2.9 for orchestration, and
`BUILD_PLAN.md`'s Stage 5 task `5.1` asked for `pipeline/dag.py` as "an
Airflow DAG," with an explicit scope-check permitting the DAG to be
verified by "a unit test that imports the DAG and asserts task
dependencies/retry config (no live Airflow required)" rather than a live
scheduler.

Before writing `pipeline/dag.py`, this decision needed settling: does
`apache-airflow` actually belong in this project's dependency set at all,
even just as a library (not a running scheduler)?

## What was tried

1. Installed `apache-airflow==2.9.3` in an isolated scratch venv, using
   Airflow's own official constraints file for Python 3.11 (the only
   supported installation method — Airflow's dependency graph is too
   version-sensitive for a plain `pip install` to be trusted). It installed
   cleanly there, and `pip check` reported no conflicts, so building a real
   DAG using Airflow's own `DAG`/`PythonOperator` classes looked viable.
2. Building an actual `DAG` object (not even running one — just
   constructing it and adding two tasks) revealed a real side effect: it
   created `~/airflow/logs/` in the actual home directory, unprompted. Any
   test suite importing a module that builds a DAG would need `AIRFLOW_HOME`
   pinned to a contained, disposable location *before* Airflow is first
   imported in the process — a real, non-obvious gotcha to guard against,
   not a blocker on its own.
3. Installed `apache-airflow==2.9.3` (same constraints file) into *this
   project's actual `.venv`*, alongside its real, already-resolved
   dependencies (`pydantic-settings==2.9.1`, which had pulled in
   `pydantic==2.13.4` / `pydantic-core==2.46.4`). This is where it broke:
   Airflow's constraints file pins `typing-extensions==4.12.2`. Both
   `pydantic-core` and `typing-inspection` (a `pydantic` transitive
   dependency) require `typing-extensions>=4.14.1` / `>=4.15.0`. After the
   Airflow install, `import pydantic` raised:

   ```
   ImportError: cannot import name 'Sentinel' from 'typing_extensions'
   ```

   This is not a `pip check` cosmetic warning — it's a hard import failure.
   `pipeline.config.Settings` (this project's config layer, built on
   `pydantic-settings`) stopped working, and with it, the entire test suite
   (`tests/conftest.py` imports it) failed to even collect.

The scratch-venv probe in step 1 didn't catch this because it never had
this project's actual, already-resolved `pydantic` ecosystem installed
first — a clean, empty venv and a project with real dependency history are
different tests, and only the second one is the one that matters.

## Decision

**`pipeline/dag.py` does not depend on `apache-airflow`, or any other
orchestration framework, at all.** It defines the DAG as a
framework-agnostic task graph — plain dataclasses for tasks and
dependencies, a small in-process runner implementing retries with
exponential backoff, dependency-ordered execution, and failure alerting.
This is not a downgrade of ambition relative to "write an Airflow DAG" — it
implements the actual orchestration *behavior* the plan cares about
(retries, backoff, dependency ordering, alerting on final failure, no
cascade/corruption on a failed task) in a form that:

- Has zero risk of breaking this project's real dependencies, because it
  adds none.
- Is directly unit-testable with no external process, metadata database,
  or scheduler — satisfying Stage 5's own scope-check more thoroughly than
  a real-Airflow DAG would have (that route would still need `AIRFLOW_HOME`
  isolation per the gotcha above, and either a live scheduler or Airflow's
  own `dag.test()`, which itself needs a metadata DB).
- Ports to a real orchestrator later as a thin adapter: each task's
  Python callable is already a plain function; wiring it into Airflow (or
  Prefect, or Dagster, or systemd timers) is "wrap this callable in that
  framework's task primitive," not a rewrite.

## Consequences

**Positive:**
- No new dependency, no dependency conflict, no `AIRFLOW_HOME` side-effect
  management needed in tests or CI.
- `pipeline/dag.py`'s retry/backoff/alerting logic is exercised by fast,
  deterministic unit tests (including Stage 5's chaos test) with no
  external infrastructure.

**Negative:**
- This is not literally "an Airflow DAG" as `BUILD_PLAN.md`'s original task
  text asked for. A reviewer expecting to see `from airflow import DAG`
  will not find it — this ADR and `AGENTS.md`'s stack note are the record
  of why, so that absence reads as a deliberate, verified decision rather
  than an unstated gap.
- If this pipeline is ever deployed onto a real Airflow instance, someone
  still has to write the adapter layer (wrapping `pipeline.dag`'s task
  callables in `PythonOperator`s) and resolve Airflow's dependency
  constraints against whatever this project's dependency set has drifted to
  by then. That work is deferred, not eliminated.

## Revisit if

A client's actual production environment already runs Airflow (in which
case Airflow's dependency constraints are that environment's problem to
solve, isolated from this repo's own venv — e.g. this pipeline's connector
code is invoked as an Airflow task in a separate Airflow deployment, not
installed into the same venv as Airflow itself), or if `pydantic`
downgrades enough that the conflict above no longer applies (unlikely to
be worth waiting for).
