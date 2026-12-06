#!/usr/bin/env bash
# Run Vakriti 2.0 locally: Demo State e-Services portal (:8090, from ../Portal), API (:8080), web app (:5173).
# This now simply runs the root ../dev.sh. The old CMCHIS mock portal (Backend/portal-mock) is kept only for the
# legacy portal chaos eval; start it by hand if you need it:
#   cd Backend/portal-mock && ../.venv/bin/uvicorn portal:app --port 8090
set -euo pipefail
exec "$(cd "$(dirname "$0")/.." && pwd)/dev.sh" "$@"
