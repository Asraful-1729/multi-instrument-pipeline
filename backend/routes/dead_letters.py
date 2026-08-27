"""GET /api/dead-letters (BUILD_PLAN task 7.2)."""

from __future__ import annotations

from typing import Annotated, Any

import psycopg
from fastapi import APIRouter, Depends, Query

from backend.deps import get_db
from backend.schemas import DeadLetterOut

router = APIRouter(prefix="/api", tags=["dead-letters"])


@router.get("/dead-letters", response_model=list[DeadLetterOut])
def list_dead_letters(
    conn: Annotated[psycopg.Connection[Any], Depends(get_db)],
    connector: str | None = None,
    limit: Annotated[int, Query(ge=1, le=1000)] = 200,
) -> list[DeadLetterOut]:
    base = (
        "SELECT id, run_id, connector, source_file, row_number, raw_fragment, "
        "reason, detected_at FROM dead_letters"
    )
    with conn.cursor() as cur:
        if connector is not None:
            cur.execute(
                f"{base} WHERE connector = %s ORDER BY detected_at DESC LIMIT %s",
                (connector, limit),
            )
        else:
            cur.execute(f"{base} ORDER BY detected_at DESC LIMIT %s", (limit,))
        rows = cur.fetchall()
    return [
        DeadLetterOut(
            id=row[0],
            run_id=row[1],
            connector=row[2],
            source_file=row[3],
            row_number=row[4],
            raw_fragment=row[5],
            reason=row[6],
            detected_at=row[7],
        )
        for row in rows
    ]
