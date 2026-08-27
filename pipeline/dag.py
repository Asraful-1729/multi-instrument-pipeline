"""Orchestration DAG for the multi-instrument pipeline (BUILD_PLAN tasks
5.1, 5.2, 5.5): freshness checks -> per-connector ingest -> cross-instrument
join.

Not an Airflow DAG — see docs/adr/0003-airflow-dependency-scope.md for why
(apache-airflow's own official-constraints install breaks this project's
pydantic install, verified by actually installing it). This module
implements the orchestration *behavior* the plan cares about — dependency-
ordered execution, retries with exponential backoff, failure alerting
exactly once per ultimately-failed task (not once per retry), and no
cascade/corruption from one failed task into unrelated ones — in plain
Python, directly unit-testable with no external scheduler or metadata
database.

Re-running a task is always safe to retry from scratch: `_ingest`
re-scans its whole connector directory rather than tracking "already
processed" files separately, relying entirely on Stage 3's idempotent,
per-file transactional load (connectors/*, pipeline.load) to make
re-processing an already-loaded file a safe no-op.
"""

from __future__ import annotations

import time
from collections.abc import Callable
from dataclasses import dataclass
from datetime import timedelta
from pathlib import Path

import structlog

from analysis.cross_instrument_join import (
    join_plate_reader_qpcr,
    load_plate_reader_records,
    load_qpcr_records,
)
from pipeline.alerting import FailureAlert, send_failure_alert
from pipeline.config import Settings
from pipeline.db import apply_migrations, get_connection
from pipeline.freshness import check_data_freshness
from pipeline.load import PARSERS, load_parse_result

logger = structlog.get_logger(__name__)


class TaskExecutionError(Exception):
    """Raised by a task callable to report which specific file (if any)
    triggered the failure, so `_on_failure` can produce a precise alert
    without threading Airflow-style per-file context through the generic
    `run_dag` engine below, which stays business-logic-agnostic."""

    def __init__(self, task_id: str, detail: str, source_file: str | None = None) -> None:
        super().__init__(detail)
        self.task_id = task_id
        self.detail = detail
        self.source_file = source_file


# --- Generic DAG engine (no knowledge of this pipeline's specific tasks) ---


@dataclass(frozen=True, slots=True)
class Task:
    """One node in the DAG. Retry policy (task 5.2): exponential backoff,
    `max_attempts` total attempts (default 3, i.e. up to 2 retries)."""

    task_id: str
    depends_on: tuple[str, ...] = ()
    max_attempts: int = 3
    retry_delay_seconds: float = 1.0
    retry_backoff_multiplier: float = 2.0


class DagValidationError(Exception):
    """Raised for a malformed DAG: duplicate task ids, a dependency on a
    task that doesn't exist, or a dependency cycle."""


@dataclass(frozen=True, slots=True)
class Dag:
    dag_id: str
    tasks: tuple[Task, ...]

    def __post_init__(self) -> None:
        ids = [t.task_id for t in self.tasks]
        if len(ids) != len(set(ids)):
            dupes = sorted({i for i in ids if ids.count(i) > 1})
            raise DagValidationError(f"duplicate task_id(s): {dupes}")

        known = set(ids)
        for task in self.tasks:
            missing = [dep for dep in task.depends_on if dep not in known]
            if missing:
                raise DagValidationError(
                    f"task {task.task_id!r} depends on unknown task(s): {missing}"
                )

        self.execution_order()  # raises DagValidationError on a cycle

    def execution_order(self) -> list[str]:
        """Task ids in an order where every task appears after all of its
        dependencies (a topological sort)."""
        by_id = {t.task_id: t for t in self.tasks}
        state: dict[str, bool] = {}  # False = in progress (on the stack), True = done
        order: list[str] = []

        def visit(task_id: str, stack: tuple[str, ...]) -> None:
            if state.get(task_id) is True:
                return
            if state.get(task_id) is False:
                cycle = " -> ".join((*stack, task_id))
                raise DagValidationError(f"dependency cycle: {cycle}")
            state[task_id] = False
            for dep in by_id[task_id].depends_on:
                visit(dep, (*stack, task_id))
            state[task_id] = True
            order.append(task_id)

        for task in self.tasks:
            visit(task.task_id, ())
        return order


@dataclass(frozen=True, slots=True)
class TaskResult:
    task_id: str
    succeeded: bool
    attempts: int
    error: str | None = None


@dataclass(frozen=True, slots=True)
class DagRunResult:
    task_results: tuple[TaskResult, ...]

    @property
    def succeeded(self) -> bool:
        return all(r.succeeded for r in self.task_results)

    def result_for(self, task_id: str) -> TaskResult:
        for result in self.task_results:
            if result.task_id == task_id:
                return result
        raise KeyError(task_id)


def run_dag(
    dag: Dag,
    callables: dict[str, Callable[[], None]],
    *,
    on_failure: Callable[[str, Exception], None] | None = None,
    sleep: Callable[[float], None] = time.sleep,
) -> DagRunResult:
    """Execute *dag*'s tasks in dependency order, retrying each failed task
    per its own retry policy before giving up on it.

    A task that ultimately fails (every attempt exhausted) calls
    *on_failure* exactly once — not once per attempt, to avoid an alert
    storm across retries. Its downstream tasks are marked failed and
    skipped (never run against missing/incomplete upstream data), but
    tasks that don't depend on the failed one still run normally: one
    task's failure does not cascade beyond what actually depends on it.
    """
    by_id = {t.task_id: t for t in dag.tasks}
    results: dict[str, TaskResult] = {}
    unavailable: set[str] = set()

    for task_id in dag.execution_order():
        task = by_id[task_id]

        blocked_by = [dep for dep in task.depends_on if dep in unavailable]
        if blocked_by:
            unavailable.add(task_id)
            results[task_id] = TaskResult(
                task_id, succeeded=False, attempts=0, error=f"upstream failed: {blocked_by}"
            )
            continue

        callable_ = callables[task_id]
        delay = task.retry_delay_seconds
        last_error: Exception | None = None

        for attempt in range(1, task.max_attempts + 1):
            try:
                callable_()
                last_error = None
                break
            except Exception as exc:
                last_error = exc
                logger.warning(
                    "task_attempt_failed",
                    task_id=task_id,
                    attempt=attempt,
                    max_attempts=task.max_attempts,
                    error=str(exc),
                )
                if attempt < task.max_attempts:
                    sleep(delay)
                    delay *= task.retry_backoff_multiplier

        if last_error is None:
            results[task_id] = TaskResult(task_id, succeeded=True, attempts=attempt)
        else:
            results[task_id] = TaskResult(
                task_id, succeeded=False, attempts=task.max_attempts, error=str(last_error)
            )
            unavailable.add(task_id)
            if on_failure is not None:
                on_failure(task_id, last_error)

    return DagRunResult(task_results=tuple(results[t.task_id] for t in dag.tasks))


# --- This pipeline's actual DAG and task callables ---

_CONNECTORS = tuple(sorted(PARSERS))


def _freshness_task_id(connector: str) -> str:
    return f"check_freshness_{connector}"


def _ingest_task_id(connector: str) -> str:
    return f"ingest_{connector}"


_JOIN_TASK_ID = "cross_instrument_join"


def build_pipeline_dag() -> Dag:
    """freshness(connector) -> ingest(connector) for each connector; the
    join runs once plate_reader and qpcr (the two connectors it joins,
    per docs/schema_decisions.md) have both ingested."""
    tasks: list[Task] = []
    for connector in _CONNECTORS:
        tasks.append(Task(task_id=_freshness_task_id(connector)))
        tasks.append(
            Task(task_id=_ingest_task_id(connector), depends_on=(_freshness_task_id(connector),))
        )
    tasks.append(
        Task(
            task_id=_JOIN_TASK_ID,
            depends_on=(_ingest_task_id("plate_reader"), _ingest_task_id("qpcr")),
        )
    )
    return Dag(dag_id="multi_instrument_pipeline", tasks=tuple(tasks))


def _files_to_ingest(directory: Path) -> list[Path]:
    """Every real file in *directory*, skipping dotfiles (e.g. a repo's
    `.gitkeep` placeholder) which aren't instrument data and could
    otherwise trip a connector that treats an empty/unrecognized file as
    an error rather than a harmless empty parse."""
    if not directory.is_dir():
        return []
    return sorted(p for p in directory.iterdir() if p.is_file() and not p.name.startswith("."))


def _make_freshness_check(connector: str, settings: Settings) -> Callable[[], None]:
    def _check() -> None:
        directory = settings.raw_data_dir / connector
        sla = timedelta(hours=settings.data_freshness_sla_hours)
        check_data_freshness(directory, sla)

    return _check


def _make_ingest(connector: str, settings: Settings) -> Callable[[], None]:
    def _ingest() -> None:
        directory = settings.raw_data_dir / connector
        parse_fn = PARSERS[connector]
        conn = get_connection(settings)
        try:
            apply_migrations(conn)
            for path in _files_to_ingest(directory):
                try:
                    result = parse_fn(path)
                    load_parse_result(conn, connector, result, settings=settings)
                except Exception as exc:
                    raise TaskExecutionError(
                        task_id=_ingest_task_id(connector),
                        detail=f"{type(exc).__name__}: {exc}",
                        source_file=str(path),
                    ) from exc
        finally:
            conn.close()

    return _ingest


def _make_join(settings: Settings) -> Callable[[], None]:
    def _join() -> None:
        conn = get_connection(settings)
        try:
            plate_reader_df = load_plate_reader_records(conn)
            qpcr_df = load_qpcr_records(conn)
            result = join_plate_reader_qpcr(plate_reader_df, qpcr_df)
            logger.info(
                "cross_instrument_join_completed",
                matched=result.matched.height,
                plate_reader_match_rate=result.plate_reader_match_rate,
                qpcr_match_rate=result.qpcr_match_rate,
            )
        finally:
            conn.close()

    return _join


def build_pipeline_callables(settings: Settings | None = None) -> dict[str, Callable[[], None]]:
    settings = settings or Settings()
    callables: dict[str, Callable[[], None]] = {}
    for connector in _CONNECTORS:
        callables[_freshness_task_id(connector)] = _make_freshness_check(connector, settings)
        callables[_ingest_task_id(connector)] = _make_ingest(connector, settings)
    callables[_JOIN_TASK_ID] = _make_join(settings)
    return callables


def make_alerting_callback(settings: Settings) -> Callable[[str, Exception], None]:
    """DAG-level on_failure hook (task 5.3 wiring): fires once per
    ultimately-failed task (see run_dag), using TaskExecutionError's captured
    source_file when available, falling back to the bare task_id for
    tasks (freshness checks, the join) that aren't about one specific
    file."""

    def _on_failure(task_id: str, error: Exception) -> None:
        if isinstance(error, TaskExecutionError):
            source_file = error.source_file or task_id
            reason = error.detail
        else:
            source_file = task_id
            reason = str(error)

        connector = task_id.removeprefix("check_freshness_").removeprefix("ingest_")
        alert = FailureAlert(connector=connector, source_file=source_file, reason=reason)
        send_failure_alert(settings.alert_webhook_url, alert)

    return _on_failure


def run_pipeline(
    settings: Settings | None = None, sleep: Callable[[float], None] = time.sleep
) -> DagRunResult:
    """Build and run the real pipeline DAG end to end, with alerting wired
    up. Entry point for an operator (or a future orchestrator adapter) to
    call; tests exercise `run_dag` directly with the pieces this function
    assembles, for finer control."""
    settings = settings or Settings()
    dag = build_pipeline_dag()
    callables = build_pipeline_callables(settings)
    on_failure = make_alerting_callback(settings)
    return run_dag(dag, callables, on_failure=on_failure, sleep=sleep)
