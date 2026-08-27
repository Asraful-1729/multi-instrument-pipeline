"""GET /api/join (BUILD_PLAN task 7.2)."""

from __future__ import annotations

from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends

from analysis.cross_instrument_join import (
    join_plate_reader_qpcr,
    load_plate_reader_records,
    load_qpcr_records,
)
from backend.deps import get_db
from backend.schemas import JoinRowsOut, JoinSummaryOut

router = APIRouter(prefix="/api", tags=["join"])

# Bounded preview — demo-scale data is small, but an unbounded payload
# would be a real problem at any real scale. Not configurable via a query
# param (unlike the runs/dead-letters `limit`): this is a display cap, not
# a pagination feature.
_PREVIEW_ROW_LIMIT = 500


@router.get("/join", response_model=JoinRowsOut)
def get_join(conn: Annotated[psycopg.Connection[Any], Depends(get_db)]) -> JoinRowsOut:
    plate_reader_df = load_plate_reader_records(conn)
    qpcr_df = load_qpcr_records(conn)
    result = join_plate_reader_qpcr(plate_reader_df, qpcr_df)
    return JoinRowsOut(
        summary=JoinSummaryOut(
            matched=result.matched.height,
            unmatched_plate_reader=result.unmatched_plate_reader.height,
            unmatched_qpcr=result.unmatched_qpcr.height,
            plate_reader_match_rate=result.plate_reader_match_rate,
            qpcr_match_rate=result.qpcr_match_rate,
        ),
        matched=result.matched.head(_PREVIEW_ROW_LIMIT).to_dicts(),
        unmatched_plate_reader=result.unmatched_plate_reader.head(_PREVIEW_ROW_LIMIT).to_dicts(),
        unmatched_qpcr=result.unmatched_qpcr.head(_PREVIEW_ROW_LIMIT).to_dicts(),
    )
