# Dashboard frontend

React + TypeScript + Vite SPA for the pipeline dashboard (BUILD_PLAN Stage 7).
See the repo root `README.md` for the full project and `make dashboard` for
running this alongside the backend and Postgres.

## Local development

```sh
npm install
npm run dev        # http://localhost:5173, proxies /api to localhost:8000
```

Requires the backend running separately: `uvicorn backend.main:app --reload`
(see `backend/main.py`).

## Scripts

- `npm run dev` — Vite dev server with HMR
- `npm run build` — type-checks (`tsc -b`) and builds the production bundle
- `npm run typecheck` — `tsc -b --noEmit`
- `npm run lint` — oxlint
- `npm run preview` — serve the production build locally
