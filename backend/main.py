"""FastAPI backend for the pipeline dashboard (BUILD_PLAN Stage 7).

No authentication — this is a local/demo tool, the same stated scope as
the rest of this project (see README.md's "Known, deliberate gaps"). CORS
is locked to specific known origins, not "*".

Run directly with `uvicorn backend.main:app --reload`, or via
`make dashboard` (Docker Compose, `webapp` profile).
"""

from __future__ import annotations

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from backend.routes import actions, dead_letters, join, report, runs

# Vite's dev server, and nginx's port in the `webapp` compose profile
# (see docker-compose.yml) — not "*": this API can trigger real pipeline
# actions, so it shouldn't accept requests from an arbitrary origin.
_ALLOWED_ORIGINS = [
    "http://localhost:5173",
    "http://localhost:8080",
]

app = FastAPI(title="Multi-Instrument Pipeline Dashboard")

app.add_middleware(
    CORSMiddleware,
    allow_origins=_ALLOWED_ORIGINS,
    allow_methods=["GET", "POST"],
    allow_headers=["*"],
)

app.include_router(report.router)
app.include_router(runs.router)
app.include_router(dead_letters.router)
app.include_router(join.router)
app.include_router(actions.router)


@app.get("/api/health")
def health() -> dict[str, str]:
    return {"status": "ok"}
