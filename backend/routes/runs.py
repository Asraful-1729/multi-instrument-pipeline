"""GET /api/ingestion-runs (BUILD_PLAN task 7.2)."""

from __future__ import annotations

from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, Query

from backend.deps import get_db
from backend.schemas import IngestionRunOut

router = APIRouter(prefix="/api", tags=["runs"])


@router.get("/ingestion-runs", response_model=list[IngestionRunOut])
def list_ingestion_runs(
    conn: Annotated[psycopg.Connection[Any], Depends(get_db)],
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[IngestionRunOut]:
    with conn.cursor() as cur:
        cur.execute(
            "SELECT run_id, connector, source_file, started_at, finished_at, status, "
            "records_loaded, dead_letter_count FROM ingestion_runs "
            "ORDER BY started_at DESC LIMIT %s",
            (limit,),
        )
        rows = cur.fetchall()
    return [
        IngestionRunOut(
            run_id=row[0],
            connector=row[1],
            source_file=row[2],
            started_at=row[3],
            finished_at=row[4],
            status=row[5],
            records_loaded=row[6],
            dead_letter_count=row[7],
        )
        for row in rows
    ]
