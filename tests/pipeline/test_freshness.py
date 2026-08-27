"""Tests for pipeline.freshness (BUILD_PLAN task 5.4)."""

from __future__ import annotations

import os
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest

from pipeline.freshness import DataFreshnessError, check_data_freshness

_NOW = datetime(2026, 8, 27, 12, 0, 0, tzinfo=UTC)
_SLA = timedelta(hours=24)


def _touch_with_mtime(path: Path, mtime: datetime) -> None:
    path.write_text("data")
    ts = mtime.timestamp()
    os.utime(path, (ts, ts))


def test_passes_when_a_file_is_within_the_sla(tmp_path: Path) -> None:
    _touch_with_mtime(tmp_path / "recent.csv", _NOW - timedelta(hours=1))
    check_data_freshness(tmp_path, _SLA, now=_NOW)  # must not raise


def test_raises_when_newest_file_exceeds_the_sla(tmp_path: Path) -> None:
    _touch_with_mtime(tmp_path / "stale.csv", _NOW - timedelta(hours=25))
    with pytest.raises(DataFreshnessError, match="exceeding the"):
        check_data_freshness(tmp_path, _SLA, now=_NOW)


def test_raises_when_directory_has_no_files(tmp_path: Path) -> None:
    with pytest.raises(DataFreshnessError, match="contains no files"):
        check_data_freshness(tmp_path, _SLA, now=_NOW)


def test_raises_when_directory_does_not_exist(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist"
    with pytest.raises(DataFreshnessError, match="does not exist"):
        check_data_freshness(missing, _SLA, now=_NOW)


def test_uses_the_newest_file_not_the_oldest(tmp_path: Path) -> None:
    """A directory with one stale file and one fresh file must pass — the
    check is about whether *new* data is still arriving, not about every
    file being recent."""
    _touch_with_mtime(tmp_path / "old.csv", _NOW - timedelta(days=10))
    _touch_with_mtime(tmp_path / "fresh.csv", _NOW - timedelta(hours=1))
    check_data_freshness(tmp_path, _SLA, now=_NOW)  # must not raise


def test_ignores_subdirectories(tmp_path: Path) -> None:
    """A subdirectory (however recently created) is not a file and must
    not count toward freshness."""
    (tmp_path / "subdir").mkdir()
    with pytest.raises(DataFreshnessError, match="contains no files"):
        check_data_freshness(tmp_path, _SLA, now=_NOW)


def test_defaults_now_to_the_current_time(tmp_path: Path) -> None:
    _touch_with_mtime(tmp_path / "recent.csv", datetime.now(UTC))
    check_data_freshness(tmp_path, _SLA)  # no `now=` passed; must not raise
