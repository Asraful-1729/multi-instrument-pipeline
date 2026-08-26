"""Tests for pipeline.load: idempotent loading, dead-letter persistence,
audit trail on failure, and lineage traceability
(BUILD_PLAN tasks 3.2, 3.3, 3.5)."""

from __future__ import annotations

import uuid
from pathlib import Path
from typing import Any, ClassVar, cast

import polars as pl
import psycopg
import pytest

from connectors.plate_reader.parser import parse_plate_reader_csv
from connectors.qpcr.parser import parse_qpcr_csv
from pipeline.config import Settings
from pipeline.load import LoadSummary, load_parse_result


def _unique_source_file(tmp_path: Path, name: str) -> Path:
    # A source_file path unique to this test invocation is this test
    # suite's isolation strategy (see tests/pipeline/conftest.py) — no
    # other test's rows can collide with this one's.
    return tmp_path / f"{uuid.uuid4().hex}_{name}"


def _settings(tmp_path: Path) -> Settings:
    return Settings(processed_data_dir=tmp_path / "processed")


def test_load_parse_result_rejects_unknown_connector() -> None:
    """Rejected before any connection use, so this needs no live Postgres —
    unlike every other test in this module, which is why it's not marked
    `integration`."""

    class _FakeResult:
        source_file = "irrelevant.csv"
        records = pl.DataFrame()
        dead_letters: ClassVar[list[Any]] = []

    with pytest.raises(ValueError, match="unknown connector"):
        load_parse_result(
            cast("psycopg.Connection[Any]", None), "not_a_real_connector", _FakeResult()
        )


@pytest.mark.integration
def test_load_empty_parse_result_loads_nothing_and_writes_no_parquet(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """A header-only/empty source file (a real connector output shape, per
    each connector's own empty-file tests) must load cleanly: zero records,
    zero dead letters, and no Parquet file — not an error."""
    csv_path = _unique_source_file(tmp_path, "empty.csv")
    csv_path.write_text("well_id,absorbance,wavelength,timestamp\n")
    result = parse_plate_reader_csv(csv_path)
    assert result.records.height == 0
    assert result.dead_letters == []

    summary = load_parse_result(pg_conn, "plate_reader", result, settings=_settings(tmp_path))

    assert summary.records_loaded == 0
    assert summary.records_skipped_duplicate == 0
    assert summary.dead_letter_count == 0
    assert summary.parquet_path is None

    with pg_conn.cursor() as cur:
        cur.execute(
            "SELECT status, records_loaded FROM ingestion_runs WHERE run_id = %s",
            (summary.run_id,),
        )
        assert cur.fetchone() == ("success", 0)


@pytest.mark.integration
def test_load_happy_path_writes_records_dead_letters_and_parquet(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    csv_path = _unique_source_file(tmp_path, "plate.csv")
    csv_path.write_text(
        "well_id,absorbance,wavelength,timestamp,operator,method\n"
        "A1,0.512,450,2026-08-23T14:30:00,jsmith,endpoint\n"
        "A2,0.611,450,2026-08-23T14:31:00,jsmith,endpoint\n"
        "BAD,notanumber,450,2026-08-23T14:32:00,jsmith,endpoint\n"
    )
    result = parse_plate_reader_csv(csv_path)
    assert result.records.height == 2
    assert len(result.dead_letters) == 1

    summary = load_parse_result(pg_conn, "plate_reader", result, settings=_settings(tmp_path))

    assert isinstance(summary, LoadSummary)
    assert summary.records_loaded == 2
    assert summary.records_skipped_duplicate == 0
    assert summary.dead_letter_count == 1
    assert summary.parquet_path is not None
    assert summary.parquet_path.exists()

    with pg_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM plate_reader_records WHERE source_file = %s",
            (str(csv_path),),
        )
        assert cur.fetchone() == (2,)

        cur.execute("SELECT count(*) FROM dead_letters WHERE source_file = %s", (str(csv_path),))
        assert cur.fetchone() == (1,)

        cur.execute(
            "SELECT status, records_loaded, dead_letter_count FROM ingestion_runs "
            "WHERE run_id = %s",
            (summary.run_id,),
        )
        assert cur.fetchone() == ("success", 2, 1)


@pytest.mark.integration
def test_reloading_same_source_file_is_idempotent(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    csv_path = _unique_source_file(tmp_path, "qpcr.csv")
    csv_path.write_text("sample_id,ct,target,well_position\nS1,22.4,GAPDH,A1\nS2,,GAPDH,A2\n")
    result = parse_qpcr_csv(csv_path)
    settings = _settings(tmp_path)

    first = load_parse_result(pg_conn, "qpcr", result, settings=settings)
    assert first.records_loaded == 2
    assert first.records_skipped_duplicate == 0

    second = load_parse_result(pg_conn, "qpcr", result, settings=settings)
    assert second.records_loaded == 0
    assert second.records_skipped_duplicate == 2

    with pg_conn.cursor() as cur:
        cur.execute("SELECT count(*) FROM qpcr_records WHERE source_file = %s", (str(csv_path),))
        # Exactly 2 rows total after two loader runs, not 4 — this is the
        # test that actually proves idempotency (task 3.3's acceptance
        # criterion), not just that the loader ran twice without error.
        assert cur.fetchone() == (2,)


@pytest.mark.integration
def test_failed_load_rolls_back_records_but_marks_run_failed(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """A record violating a DB constraint (here: NOT NULL well_id) must not
    leave partial rows behind, and the failure itself must be durably
    recorded — not silently vanish with the rolled-back transaction."""
    source_file = str(_unique_source_file(tmp_path, "fail.csv"))
    bad_records = pl.DataFrame(
        {
            "instrument": ["plate_reader", "plate_reader"],
            "run_date": ["2026-08-23", "2026-08-23"],
            "operator": ["jsmith", "jsmith"],
            "method": ["endpoint", "endpoint"],
            "well_id": ["A1", None],
            "absorbance": [0.5, 0.6],
            "wavelength": [450.0, 450.0],
            "timestamp": ["2026-08-23T00:00:00", "2026-08-23T00:00:00"],
            "source_file": [source_file, source_file],
            "transform_version": ["1", "1"],
            "ingested_at": ["2026-08-26T00:00:00+00:00", "2026-08-26T00:00:00+00:00"],
        }
    )

    class _FakeResult:
        def __init__(self, source_file: str, records: pl.DataFrame) -> None:
            self.source_file = source_file
            self.records = records
            self.dead_letters: list[Any] = []

    fake_result = _FakeResult(source_file, bad_records)

    with pytest.raises(psycopg.errors.NotNullViolation):
        load_parse_result(pg_conn, "plate_reader", fake_result, settings=_settings(tmp_path))

    with pg_conn.cursor() as cur:
        cur.execute(
            "SELECT count(*) FROM plate_reader_records WHERE source_file = %s",
            (source_file,),
        )
        assert cur.fetchone() == (0,), "a failed load must not leave partial rows"

        cur.execute(
            "SELECT status FROM ingestion_runs WHERE source_file = %s "
            "ORDER BY started_at DESC LIMIT 1",
            (source_file,),
        )
        assert cur.fetchone() == ("failed",), "a failed load must be durably recorded, not vanish"


@pytest.mark.integration
def test_lineage_query_traces_record_to_source_file_and_transform_version(
    pg_conn: psycopg.Connection[Any], tmp_path: Path
) -> None:
    """BUILD_PLAN task 3.5: given a harmonized row, a query traces it back
    to its exact source_file and transform_version. (See pipeline/load.py's
    module docstring: NOT to a numeric source row number — no connector
    carries one through to a successfully parsed record today. This test
    proves what the loader actually delivers, not more.)"""
    csv_path = _unique_source_file(tmp_path, "plate.csv")
    csv_path.write_text(
        "well_id,absorbance,wavelength,timestamp\nA1,0.512,450,2026-08-23T14:30:00\n"
    )
    result = parse_plate_reader_csv(csv_path)
    summary = load_parse_result(pg_conn, "plate_reader", result, settings=_settings(tmp_path))
    assert summary.records_loaded == 1

    # The lineage query: start from one harmonized row's row_hash, recover
    # its exact source_file, transform_version, and the run that loaded it.
    with pg_conn.cursor() as cur:
        cur.execute(
            "SELECT r.source_file, r.transform_version, r.run_id, i.status, i.started_at "
            "FROM plate_reader_records r "
            "JOIN ingestion_runs i ON i.run_id = r.run_id "
            "WHERE r.source_file = %s AND r.well_id = %s",
            (str(csv_path), "A1"),
        )
        row = cur.fetchone()

    assert row is not None
    source_file, transform_version, run_id, status, started_at = row
    assert source_file == str(csv_path)
    assert transform_version == "1"
    assert run_id == summary.run_id
    assert status == "success"
    assert started_at is not None
