"""Pydantic response models for the dashboard API (BUILD_PLAN Stage 7).

Well-defined, few-field responses (report/runs/dead-letters summaries) get
fully-typed models. The join's row *previews* (`JoinRowsOut.matched` etc.)
are typed as `list[dict[str, Any]]` instead — their column set is whatever
the harmonized schema for that connector happens to be, which is exactly
the kind of table-of-arbitrary-columns shape a fully-typed model doesn't
fit naturally.
"""

from __future__ import annotations

import uuid
from datetime import datetime
from typing import Any

from pydantic import BaseModel


class ConnectorStatsOut(BaseModel):
    connector: str
    records: int
    dead_letters: int
    dead_letter_rate: float
    operator_known_rate: float
    numeric_field: str
    outlier_count: int
    null_numeric_count: int


class JoinSummaryOut(BaseModel):
    matched: int
    unmatched_plate_reader: int
    unmatched_qpcr: int
    plate_reader_match_rate: float
    qpcr_match_rate: float


class ReportOut(BaseModel):
    generated_at: datetime
    stats: list[ConnectorStatsOut]
    run_summary: dict[str, dict[str, int]]
    join: JoinSummaryOut


class IngestionRunOut(BaseModel):
    run_id: uuid.UUID
    connector: str
    source_file: str
    started_at: datetime
    finished_at: datetime | None
    status: str
    records_loaded: int
    dead_letter_count: int


class DeadLetterOut(BaseModel):
    id: int
    run_id: uuid.UUID
    connector: str
    source_file: str
    row_number: int
    raw_fragment: str
    reason: str
    detected_at: datetime


class JoinRowsOut(BaseModel):
    summary: JoinSummaryOut
    matched: list[dict[str, Any]]
    unmatched_plate_reader: list[dict[str, Any]]
    unmatched_qpcr: list[dict[str, Any]]


class TaskResultOut(BaseModel):
    task_id: str
    succeeded: bool
    attempts: int
    error: str | None


class DagRunOut(BaseModel):
    succeeded: bool
    task_results: list[TaskResultOut]


class MigrateResultOut(BaseModel):
    applied: list[str]


class GenerateSampleDataResultOut(BaseModel):
    written: list[str]


class ResetResultOut(BaseModel):
    tables_truncated: list[str]
