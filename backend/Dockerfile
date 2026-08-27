# Pinned to a specific digest, not the floating `3.11-slim` tag — same
# reproducibility rationale as docker-compose.yml's Postgres pin. To bump
# deliberately: `docker pull python:3.11-slim`, then
# `docker inspect python:3.11-slim --format '{{index .RepoDigests 0}}'`.
FROM python@sha256:be1575ed968de893bd54f4c56315ff7c4736ce522c1bca08fd521731aafc0d76

WORKDIR /app

# Hash-verified install from the lock file, then an editable install of
# this project's own packages — mirrors `make install` exactly. Editable
# (not a wheel build) because pipeline/db.py locates db/migrations/
# relative to its own file's parent directory, assuming the source-tree
# layout copied below; a built/installed wheel would break that lookup.
COPY requirements-lock.txt pyproject.toml ./
RUN pip install --no-cache-dir --require-hashes -r requirements-lock.txt

COPY backend/ backend/
COPY pipeline/ pipeline/
COPY connectors/ connectors/
COPY analysis/ analysis/
COPY scripts/ scripts/
COPY db/ db/

RUN pip install --no-cache-dir -e . --no-deps

EXPOSE 8000
CMD ["uvicorn", "backend.main:app", "--host", "0.0.0.0", "--port", "8000"]
