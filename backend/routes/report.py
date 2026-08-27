"""GET /api/report (BUILD_PLAN task 7.2)."""

from __future__ import annotations

from dataclasses import asdict
from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends

from backend.deps import get_db
from backend.schemas import ConnectorStatsOut, JoinSummaryOut, ReportOut
from pipeline.reports.data_quality import collect_report_data

router = APIRouter(prefix="/api", tags=["report"])


@router.get("/report", response_model=ReportOut)
def get_report(conn: Annotated[psycopg.Connection[Any], Depends(get_db)]) -> ReportOut:
    data = collect_report_data(conn)
    return ReportOut(
        generated_at=data.generated_at,
        stats=[ConnectorStatsOut(**asdict(s)) for s in data.stats],
        run_summary=data.run_summary,
        join=JoinSummaryOut(
            matched=data.join_result.matched.height,
            unmatched_plate_reader=data.join_result.unmatched_plate_reader.height,
            unmatched_qpcr=data.join_result.unmatched_qpcr.height,
            plate_reader_match_rate=data.join_result.plate_reader_match_rate,
            qpcr_match_rate=data.join_result.qpcr_match_rate,
        ),
    )
