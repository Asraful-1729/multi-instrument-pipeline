"""Tests for pipeline.cli: the `python -m pipeline` entrypoint
(BUILD_PLAN task 3.4)."""

from __future__ import annotations

import subprocess
import sys
import uuid
from pathlib import Path

import pytest

from pipeline.cli import main
from pipeline.db import get_connection
from scripts.generate_sample_data import generate


def _unique_source_file(tmp_path: Path, name: str) -> Path:
    return tmp_path / f"{uuid.uuid4().hex}_{name}"


def test_load_rejects_unknown_connector_choice(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exc_info:
        main(["load", "not_a_real_connector", "irrelevant.csv"])
    assert exc_info.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_load_reports_missing_source_file(tmp_path: Path) -> None:
    missing = tmp_path / "does-not-exist.csv"
    exit_code = main(["load", "plate_reader", str(missing)])
    assert exit_code == 1


@pytest.mark.integration
def test_migrate_command_runs_cleanly() -> None:
    assert main(["migrate"]) == 0


@pytest.mark.integration
def test_python_dash_m_pipeline_entrypoint_actually_runs() -> None:
    """Calling pipeline.cli.main() directly (as every other test in this
    module does) never executes pipeline/__main__.py itself — a broken
    import or typo there would go undetected. This runs the actual
    documented command (`python -m pipeline migrate`) as a subprocess, the
    same way a user or Stage 6's `make demo` would invoke it."""
    result = subprocess.run(
        [sys.executable, "-m", "pipeline", "migrate"],
        capture_output=True,
        text=True,
        timeout=30,
        check=False,
    )
    assert result.returncode == 0, result.stderr


@pytest.mark.integration
def test_load_happy_path_via_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setenv("PROCESSED_DATA_DIR", str(tmp_path / "processed"))
    csv_path = _unique_source_file(tmp_path, "plate.csv")
    csv_path.write_text("well_id,absorbance,wavelength,timestamp\nA1,0.5,450,2026-08-23T00:00:00\n")

    exit_code = main(["load", "plate_reader", str(csv_path)])
    assert exit_code == 0

    conn = get_connection()
    try:
        with conn.cursor() as cur:
            cur.execute(
                "SELECT count(*) FROM plate_reader_records WHERE source_file = %s",
                (str(csv_path),),
            )
            assert cur.fetchone() == (1,)
    finally:
        conn.close()


@pytest.mark.integration
def test_load_command_failure_exits_nonzero_and_does_not_raise(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A record that fails at the DB layer must produce a clean non-zero
    exit from main(), not an uncaught traceback — this is the CLI's error
    boundary contract."""
    monkeypatch.setenv("PROCESSED_DATA_DIR", str(tmp_path / "processed"))
    # A plate_reader CSV with a duplicate well_id is a valid parse (both
    # rows kept, duplicate flagged in dead-letters) but not a DB failure —
    # instead, use a qpcr CSV missing a *required* column, which the parser
    # itself rejects with ValueError, to exercise the CLI's except-and-exit
    # path end to end via a real connector rather than a hand-built fake.
    csv_path = _unique_source_file(tmp_path, "qpcr_missing_column.csv")
    csv_path.write_text("sample_id,target\nS1,GAPDH\n")

    exit_code = main(["load", "qpcr", str(csv_path)])
    assert exit_code == 1


@pytest.mark.integration
def test_run_command_executes_the_full_pipeline_dag(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw_dir = tmp_path / "raw"
    generate(raw_dir)
    monkeypatch.setenv("RAW_DATA_DIR", str(raw_dir))
    monkeypatch.setenv("PROCESSED_DATA_DIR", str(tmp_path / "processed"))
    monkeypatch.setenv("DATA_FRESHNESS_SLA_HOURS", "1000000")

    exit_code = main(["run"])

    assert exit_code == 0


@pytest.mark.integration
def test_run_command_exits_nonzero_when_a_task_fails(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    raw_dir = tmp_path / "raw"
    for connector in ("plate_reader", "hplc", "flow_cytometry", "qpcr"):
        (raw_dir / connector).mkdir(parents=True)
    # qpcr file missing its required 'ct' column -> ingest_qpcr fails.
    (raw_dir / "qpcr" / "bad.csv").write_text("sample_id,target\nS1,GAPDH\n")
    monkeypatch.setenv("RAW_DATA_DIR", str(raw_dir))
    monkeypatch.setenv("PROCESSED_DATA_DIR", str(tmp_path / "processed"))
    monkeypatch.setenv("DATA_FRESHNESS_SLA_HOURS", "1000000")

    exit_code = main(["run"])

    assert exit_code == 1
