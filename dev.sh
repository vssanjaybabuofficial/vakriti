#!/usr/bin/env bash
# Run Vakriti locally: mock portal (:8090), backend (:8080), console dev server (:5173).
set -euo pipefail
cd "$(dirname "$0")"
trap 'kill 0' EXIT
(cd portal-mock && ../backend/.venv/bin/uvicorn portal:app --port 8090 --log-level warning) &
(cd backend && uv run uvicorn app.main:app --port 8080 --reload) &
(cd console && npm run dev) &
wait
