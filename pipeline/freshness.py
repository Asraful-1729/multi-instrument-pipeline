"""Data-freshness check (BUILD_PLAN task 5.4): fails loudly if a
connector's raw-data directory hasn't received a file within a configured
SLA window, instead of an ingestion DAG silently processing nothing and
looking healthy.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path


class DataFreshnessError(Exception):
    """Raised when a connector's raw-data directory has gone stale."""


def _newest_mtime(directory: Path) -> datetime | None:
    newest: datetime | None = None
    for path in directory.iterdir():
        if not path.is_file():
            continue
        mtime = datetime.fromtimestamp(path.stat().st_mtime, tz=UTC)
        if newest is None or mtime > newest:
            newest = mtime
    return newest


def check_data_freshness(directory: Path, sla: timedelta, *, now: datetime | None = None) -> None:
    """Raise DataFreshnessError unless *directory* contains at least one
    file modified within *sla* of *now* (defaults to the current UTC time).

    Raises DataFreshnessError (not a bare assertion or a silent no-op) if:
    - *directory* doesn't exist, or exists but has zero files, or
    - every file in it is older than *sla*.

    This is a plain, Airflow-independent function so it's directly
    unit-testable without any orchestration machinery — pipeline.dag wires
    it into a task, but the check itself doesn't know Airflow exists.
    """
    now = now or datetime.now(UTC)

    if not directory.is_dir():
        raise DataFreshnessError(
            f"{directory}: directory does not exist (expected at least one file "
            f"within the last {sla})"
        )

    newest = _newest_mtime(directory)
    if newest is None:
        raise DataFreshnessError(
            f"{directory}: contains no files (expected at least one within the last {sla})"
        )

    age = now - newest
    if age > sla:
        raise DataFreshnessError(
            f"{directory}: newest file is {age} old, exceeding the {sla} SLA "
            f"(newest file mtime: {newest.isoformat()})"
        )
