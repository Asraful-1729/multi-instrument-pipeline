"""Tests for pipeline.dag (BUILD_PLAN tasks 5.1, 5.2, 5.5).

Per Stage 5's own scope decision (docs/adr/0003-airflow-dependency-scope.md):
verified by importing this module and exercising its structure and
run-time behavior directly, with no live scheduler or orchestration
runtime — pipeline.dag has no such dependency to begin with.
"""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any

import psycopg
import pytest

from pipeline.config import Settings
from pipeline.dag import (
    Dag,
    DagValidationError,
    Task,
    TaskExecutionError,
    _files_to_ingest,
    build_pipeline_callables,
    build_pipeline_dag,
    make_alerting_callback,
    run_dag,
    run_pipeline,
)

# --- Generic engine: Dag/Task validation ---------------------------------


def test_dag_rejects_duplicate_task_ids() -> None:
    with pytest.raises(DagValidationError, match="duplicate"):
        Dag(dag_id="d", tasks=(Task("a"), Task("a")))


def test_dag_rejects_dependency_on_unknown_task() -> None:
    with pytest.raises(DagValidationError, match="unknown task"):
        Dag(dag_id="d", tasks=(Task("a", depends_on=("ghost",)),))


def test_dag_rejects_a_cycle() -> None:
    with pytest.raises(DagValidationError, match="cycle"):
        Dag(dag_id="d", tasks=(Task("a", depends_on=("b",)), Task("b", depends_on=("a",))))


def test_execution_order_respects_dependencies() -> None:
    dag = Dag(
        dag_id="d",
        tasks=(Task("c", depends_on=("b",)), Task("b", depends_on=("a",)), Task("a")),
    )
    order = dag.execution_order()
    assert order.index("a") < order.index("b") < order.index("c")


def test_result_for_raises_key_error_for_unknown_task_id() -> None:
    dag = Dag(dag_id="d", tasks=(Task("a"),))
    result = run_dag(dag, {"a": lambda: None})
    with pytest.raises(KeyError):
        result.result_for("does-not-exist")


def test_files_to_ingest_returns_empty_list_for_a_missing_directory(tmp_path: Path) -> None:
    assert _files_to_ingest(tmp_path / "does-not-exist") == []


# --- Generic engine: run_dag retry/backoff/skip/alert behavior -----------


def test_run_dag_retries_up_to_max_attempts_then_succeeds() -> None:
    attempts = {"n": 0}

    def flaky() -> None:
        attempts["n"] += 1
        if attempts["n"] < 3:
            raise ValueError("not yet")

    dag = Dag(dag_id="d", tasks=(Task("t", max_attempts=3, retry_delay_seconds=0),))
    result = run_dag(dag, {"t": flaky}, sleep=lambda _s: None)

    assert result.succeeded is True
    assert result.result_for("t").attempts == 3


def test_run_dag_skips_downstream_of_a_failed_task_without_running_it() -> None:
    ran: list[str] = []

    def fails() -> None:
        raise ValueError("boom")

    def records(name: str) -> None:
        ran.append(name)

    dag = Dag(
        dag_id="d",
        tasks=(
            Task("independent", max_attempts=1),
            Task("upstream", max_attempts=1),
            Task("downstream", depends_on=("upstream",)),
        ),
    )
    result = run_dag(
        dag,
        {
            "independent": lambda: records("independent"),
            "upstream": fails,
            "downstream": lambda: records("downstream"),
        },
        sleep=lambda _s: None,
    )

    assert ran == ["independent"]  # downstream never actually called
    assert result.result_for("independent").succeeded is True
    assert result.result_for("upstream").succeeded is False
    assert result.result_for("downstream").succeeded is False
    assert "upstream" in (result.result_for("downstream").error or "")
    assert result.succeeded is False


def test_run_dag_calls_on_failure_exactly_once_not_per_attempt() -> None:
    calls: list[tuple[str, str]] = []

    def always_fails() -> None:
        raise ValueError("boom")

    dag = Dag(dag_id="d", tasks=(Task("t", max_attempts=3, retry_delay_seconds=0),))
    run_dag(
        dag,
        {"t": always_fails},
        on_failure=lambda task_id, exc: calls.append((task_id, str(exc))),
        sleep=lambda _s: None,
    )

    assert calls == [("t", "boom")]


def test_run_dag_uses_exponential_backoff_delays() -> None:
    delays: list[float] = []

    def always_fails() -> None:
        raise ValueError("boom")

    dag = Dag(
        dag_id="d",
        tasks=(
            Task(
                "t",
                max_attempts=3,
                retry_delay_seconds=1.0,
                retry_backoff_multiplier=2.0,
            ),
        ),
    )
    run_dag(dag, {"t": always_fails}, sleep=delays.append)

    assert delays == [1.0, 2.0]  # two retries after the first failed attempt


# --- This pipeline's actual DAG structure --------------------------------


def test_build_pipeline_dag_has_expected_tasks_and_dependencies() -> None:
    dag = build_pipeline_dag()
    task_ids = {t.task_id for t in dag.tasks}

    for connector in ("plate_reader", "hplc", "flow_cytometry", "qpcr"):
        assert f"check_freshness_{connector}" in task_ids
        assert f"ingest_{connector}" in task_ids

    by_id = {t.task_id: t for t in dag.tasks}
    assert by_id["ingest_plate_reader"].depends_on == ("check_freshness_plate_reader",)
    assert set(by_id["cross_instrument_join"].depends_on) == {
        "ingest_plate_reader",
        "ingest_qpcr",
    }


def test_every_task_has_the_documented_retry_policy() -> None:
    """Task 5.2: exponential backoff, max 3 attempts — for every task, not
    just some of them."""
    dag = build_pipeline_dag()
    for task in dag.tasks:
        assert task.max_attempts == 3
        assert task.retry_backoff_multiplier > 1.0


def test_alerting_callback_extracts_source_file_from_task_execution_error() -> None:
    settings = Settings(alert_webhook_url=None)
    callback = make_alerting_callback(settings)
    # webhook_url=None -> send_failure_alert logs and returns False rather
    # than raising, so this only needs to prove the callback doesn't blow
    # up when given a TaskExecutionError vs. a plain exception.
    callback(
        "ingest_qpcr",
        TaskExecutionError("ingest_qpcr", "ValueError: boom", source_file="qpcr.csv"),
    )
    callback("check_freshness_hplc", ValueError("no files"))


# --- Chaos test (task 5.5): live Postgres --------------------------------


def _unique_run_date() -> str:
    return f"2026-01-01-{uuid.uuid4().hex[:8]}"


@pytest.mark.integration
def test_chaos_one_connectors_malformed_file_does_not_corrupt_others(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """The literal Stage 5 chaos test: feed one malformed instrument
    export mid-run, confirm the DAG fails that task gracefully, alerts,
    and does not corrupt or duplicate already-loaded data from earlier in
    the same run."""
    run_date = _unique_run_date()
    raw_dir = tmp_path / "raw"
    (raw_dir / "plate_reader").mkdir(parents=True)
    (raw_dir / "qpcr").mkdir(parents=True)
    (raw_dir / "hplc").mkdir(parents=True)
    (raw_dir / "flow_cytometry").mkdir(parents=True)

    (raw_dir / "plate_reader" / "plate.csv").write_text(
        f"well_id,absorbance,wavelength,timestamp,run_date\n"
        f"A1,0.5,450,2026-08-23T00:00:00,{run_date}\n"
    )
    # Malformed: missing the required 'ct' column entirely.
    (raw_dir / "qpcr" / "bad.csv").write_text(f"sample_id,target,run_date\nS1,GAPDH,{run_date}\n")
    # A harmless dotfile must not be treated as a data file (BUILD_PLAN
    # note in pipeline.dag._files_to_ingest).
    (raw_dir / "hplc" / ".gitkeep").write_text("")
    (raw_dir / "flow_cytometry" / ".gitkeep").write_text("")

    settings = Settings(
        raw_data_dir=raw_dir,
        processed_data_dir=tmp_path / "processed",
        data_freshness_sla_hours=1_000_000,  # freshness isn't what's under test here
    )

    dag = build_pipeline_dag()
    callables = build_pipeline_callables(settings)
    alerts: list[tuple[str, str]] = []
    result = run_dag(
        dag,
        callables,
        on_failure=lambda task_id, exc: alerts.append((task_id, str(exc))),
        sleep=lambda _s: None,
    )

    # plate_reader ingested successfully...
    assert result.result_for("ingest_plate_reader").succeeded is True
    # ...qpcr failed gracefully (not an uncaught crash of the whole run)...
    assert result.result_for("ingest_qpcr").succeeded is False
    assert result.result_for("ingest_qpcr").attempts == 3
    # ...alerted exactly once for the failing task...
    qpcr_alerts = [a for a in alerts if a[0] == "ingest_qpcr"]
    assert len(qpcr_alerts) == 1
    # ...the join was correctly skipped, not run against incomplete data...
    assert result.result_for("cross_instrument_join").succeeded is False
    assert result.result_for("cross_instrument_join").attempts == 0

    # ...and plate_reader's already-loaded data is intact: exactly the one
    # row loaded, not zero (corrupted) and not duplicated.
    with pg_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM plate_reader_records WHERE run_date = %s", (run_date,))
        assert cur.fetchone() == (1,)


@pytest.mark.integration
def test_chaos_retry_after_fixing_the_file_succeeds_without_duplicating(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """After the malformed file is fixed, re-running the whole DAG must
    succeed and must not duplicate the plate_reader rows already loaded
    during the earlier failed run — the idempotent load (Stage 3) carrying
    the DAG-level recovery story all the way through."""
    run_date = _unique_run_date()
    raw_dir = tmp_path / "raw"
    for connector in ("plate_reader", "qpcr", "hplc", "flow_cytometry"):
        (raw_dir / connector).mkdir(parents=True)
        (raw_dir / connector / ".gitkeep").write_text("")

    (raw_dir / "plate_reader" / "plate.csv").write_text(
        f"well_id,absorbance,wavelength,timestamp,run_date\n"
        f"A1,0.5,450,2026-08-23T00:00:00,{run_date}\n"
    )
    qpcr_csv = raw_dir / "qpcr" / "qpcr.csv"
    qpcr_csv.write_text(f"sample_id,target,run_date\nS1,GAPDH,{run_date}\n")  # missing 'ct'

    settings = Settings(
        raw_data_dir=raw_dir,
        processed_data_dir=tmp_path / "processed",
        data_freshness_sla_hours=1_000_000,
    )
    dag = build_pipeline_dag()

    first = run_dag(dag, build_pipeline_callables(settings), sleep=lambda _s: None)
    assert first.result_for("ingest_qpcr").succeeded is False

    # Fix the file, then re-run the whole DAG from scratch.
    qpcr_csv.write_text(f"sample_id,ct,target,run_date\nS1,22.4,GAPDH,{run_date}\n")
    second = run_dag(dag, build_pipeline_callables(settings), sleep=lambda _s: None)
    assert second.succeeded is True

    with pg_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM plate_reader_records WHERE run_date = %s", (run_date,))
        assert cur.fetchone() == (1,), "plate_reader row must not be duplicated across DAG runs"
        cur.execute("SELECT count(*) FROM qpcr_records WHERE run_date = %s", (run_date,))
        assert cur.fetchone() == (1,)


@pytest.mark.integration
def test_run_pipeline_assembles_and_runs_the_real_dag_end_to_end(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """run_pipeline() is the top-level entry point (what an operator or a
    future orchestrator adapter calls) — verify it actually wires
    build_pipeline_dag/build_pipeline_callables/make_alerting_callback
    together correctly, not just that each piece works in isolation."""
    run_date = _unique_run_date()
    raw_dir = tmp_path / "raw"
    for connector in ("plate_reader", "hplc", "flow_cytometry", "qpcr"):
        (raw_dir / connector).mkdir(parents=True)
    (raw_dir / "plate_reader" / "plate.csv").write_text(
        f"well_id,absorbance,wavelength,timestamp,run_date\n"
        f"A1,0.5,450,2026-08-23T00:00:00,{run_date}\n"
    )
    (raw_dir / "qpcr" / "qpcr.csv").write_text(
        f"sample_id,ct,target,run_date\nS1,22.4,GAPDH,{run_date}\n"
    )
    (raw_dir / "hplc" / "hplc.txt").write_text(
        "Peak RetTime Area Area% Height\n1 2.34 15000 45.2 3200\n"
    )
    (raw_dir / "flow_cytometry" / "flow.txt").write_text(
        "Event FSC-A SSC-A FITC-A\n1 50000 30000 1200\n"
    )

    settings = Settings(
        raw_data_dir=raw_dir,
        processed_data_dir=tmp_path / "processed",
        data_freshness_sla_hours=1_000_000,
    )

    result = run_pipeline(settings, sleep=lambda _s: None)

    assert result.succeeded is True
    assert result.result_for("cross_instrument_join").succeeded is True
