#!/usr/bin/env bash
# Run all of Vakriti 2.0 on this computer, with no cloud accounts:
#   Demo portal (Demo State e-Services)  http://localhost:8090
#   Backend API                          http://localhost:8080
#   Web app (CSC + officer)              http://localhost:5173
# Ctrl+C stops all three.
#
# Needs: uv (on PATH, or UV=/path/to/uv) and Node + npm. First time: `make setup`.
# Ports can be changed with PORTAL_PORT, API_PORT and WEB_PORT.
# Gemini: runs offline (VAKRITI_FAKE_LLM=true) unless Gemini is configured (GOOGLE_API_KEY, or VAKRITI_GCP_PROJECT
# plus `gcloud auth application-default login`). Set VAKRITI_FAKE_LLM yourself to override.
set -euo pipefail

ROOT="$(cd "$(dirname "$0")" && pwd)"
PORTAL_PORT="${PORTAL_PORT:-8090}"
API_PORT="${API_PORT:-8080}"
WEB_PORT="${WEB_PORT:-5173}"

# ------------------------------------------------------------------ tools
UV="${UV:-uv}"
UV="$(command -v "$UV" 2>/dev/null || printf '%s' "$UV")"   # a bare name like "uv" becomes its full path
if [ -z "$UV" ] || [ ! -x "$UV" ]; then
  echo "uv was not found. Install it (https://docs.astral.sh/uv/) or run: UV=/path/to/uv ./dev.sh" >&2
  exit 1
fi
command -v npm >/dev/null || { echo "npm was not found. Install Node.js 20+." >&2; exit 1; }
if [ ! -d "$ROOT/Frontend/node_modules" ]; then
  echo "Frontend/node_modules is missing. Run: make setup   (or: cd Frontend && npm install)" >&2
  exit 1
fi

port_busy() { lsof -nP -iTCP:"$1" -sTCP:LISTEN >/dev/null 2>&1; }
for p in "$PORTAL_PORT" "$API_PORT" "$WEB_PORT"; do
  if command -v lsof >/dev/null && port_busy "$p"; then
    echo "Port $p is already in use. Stop that program, or choose another port (PORTAL_PORT/API_PORT/WEB_PORT)." >&2
    exit 1
  fi
done

# Read KEY from a dotenv file (last match wins, inline comments removed).
dotenv_get() {
  [ -f "$2" ] || return 0
  grep -E "^[[:space:]]*$1=" "$2" | tail -n 1 | cut -d= -f2- | sed -e 's/[[:space:]]#.*$//' -e 's/^[[:space:]]*//' \
    -e 's/[[:space:]]*$//' -e "s/^[\"']//" -e "s/[\"']$//"
}

# ------------------------------------------------------------------ Gemini or offline
if [ -z "${VAKRITI_FAKE_LLM:-}" ]; then
  gemini_key="${GOOGLE_API_KEY:-$(dotenv_get GOOGLE_API_KEY "$ROOT/Backend/.env.secrets.local")}"
  gcp_project="${VAKRITI_GCP_PROJECT:-$(dotenv_get VAKRITI_GCP_PROJECT "$ROOT/Backend/.env")}"
  adc="${GOOGLE_APPLICATION_CREDENTIALS:-$HOME/.config/gcloud/application_default_credentials.json}"
  if [ -n "$gemini_key" ] || { [ -n "$gcp_project" ] && [ -f "$adc" ]; }; then
    export VAKRITI_FAKE_LLM=false
  else
    export VAKRITI_FAKE_LLM=true
  fi
fi
if [ "$VAKRITI_FAKE_LLM" = "true" ]; then
  # Offline: no Gemini embeddings either (memory recall uses keyword matching), so no credential warnings.
  export VAKRITI_MEMORY_EMBEDDINGS="${VAKRITI_MEMORY_EMBEDDINGS:-false}"
fi

# ------------------------------------------------------------------ settings shared by the three apps
export PORTAL_ENV=local
export PORTAL_BASE_URL="http://localhost:${PORTAL_PORT}"
export PORTAL_VAKRITI_WEBHOOK_URL="http://localhost:${API_PORT}/webhooks/portal"
if [ "$WEB_PORT" != "5173" ]; then
  export PORTAL_EXTRA_REDIRECTS="http://localhost:${WEB_PORT}/portal-linked"
fi

export VAKRITI_ENV=local
export VAKRITI_SECRETS_BACKEND=env
export VAKRITI_AUTH_MODE="${VAKRITI_AUTH_MODE:-dev}"   # "Demo login": no Firebase needed
export VAKRITI_PUBLIC_API_URL="http://localhost:${API_PORT}"
export VAKRITI_ALLOWED_ORIGINS="http://localhost:${WEB_PORT},http://127.0.0.1:${WEB_PORT}"
export VAKRITI_PORTAL_BASE_URL="http://localhost:${PORTAL_PORT}"
if [ "$WEB_PORT" != "5173" ]; then
  # The backend accepts vakriti://portal-linked, http://localhost:5173/portal-linked and this one address.
  export VAKRITI_PORTAL_REDIRECT_URI="http://localhost:${WEB_PORT}/portal-linked"
fi

export VITE_PORTAL_URL="http://localhost:${PORTAL_PORT}"
export VITE_PORTAL_REDIRECT_URI="http://localhost:${WEB_PORT}/portal-linked"
export VITE_PROXY_TARGET="http://localhost:${API_PORT}"
if [ "$API_PORT" != "8080" ]; then
  # A Frontend/.env copied from the example points at :8080, so call the API directly on any other port.
  export VITE_API_URL="http://localhost:${API_PORT}"
  export VITE_WS_URL="ws://localhost:${API_PORT}"
fi

# ------------------------------------------------------------------ start and stop
set -m  # each app gets its own process group, so stopping one stops its child processes too
PIDS=""
NAMES=""
start() {  # name dir command...
  local name="$1" dir="$2"; shift 2
  (cd "$dir" && exec "$@" </dev/null) &  # no terminal input: a background app must not grab the keyboard
  PIDS="$PIDS $!"
  NAMES="$NAMES $name:$!"
}
cleanup() {
  trap - EXIT INT TERM
  echo
  echo "Stopping Vakriti..."
  for pid in $PIDS; do kill -TERM -- "-$pid" 2>/dev/null || kill -TERM "$pid" 2>/dev/null || true; done
  wait 2>/dev/null || true
}
trap cleanup EXIT
trap 'cleanup; exit 0' INT TERM

echo "Starting Demo State e-Services portal on :$PORTAL_PORT, API on :$API_PORT, web app on :$WEB_PORT"
echo "Assistant mode: $([ "$VAKRITI_FAKE_LLM" = "true" ] && echo "offline (VAKRITI_FAKE_LLM=true)" || echo "Gemini")"
start portal "$ROOT/Portal" "$UV" run uvicorn portal.main:app --host 127.0.0.1 --port "$PORTAL_PORT" --log-level warning
start api "$ROOT/Backend" "$UV" run uvicorn app.main:app --host 127.0.0.1 --port "$API_PORT" --reload --reload-dir app
start web "$ROOT/Frontend" npm run dev -- --port "$WEB_PORT" --strictPort

# Wait until the API and portal answer, then print how to log in.
wait_for() {
  local url="$1" i=0
  while [ $i -lt 90 ]; do
    curl -fsS -o /dev/null "$url" 2>/dev/null && return 0
    i=$((i + 1)); sleep 1
  done
  return 1
}
if command -v curl >/dev/null; then
  wait_for "http://localhost:${PORTAL_PORT}/healthz" || echo "The portal did not answer yet; see its log above."
  wait_for "http://localhost:${API_PORT}/healthz" || echo "The API did not answer yet; see its log above."
fi

cat <<MSG

Vakriti is running.
  Web app (CSC + officer) : http://localhost:${WEB_PORT}
  API                     : http://localhost:${API_PORT}   (health: /healthz)
  Demo portal             : http://localhost:${PORTAL_PORT}   (fictional Demo State e-Services)

Demo accounts
  Web app "Demo login" (dev auth, no password):
    platform_admin     admin@demo.local
    district_officer   officer.north@demo.local   (D-NORTH)
    csc_operator       op1@demo.local             (CSC-N-001, D-NORTH)
    citizen            +919000000001              (mobile app, or POST /api/dev/login)
  Demo portal login: 9000000001 or 9000000002, password demo1234.
    The OTP is shown on screen (#dev-otp) and at http://localhost:${PORTAL_PORT}/dev/otp-latest
  Step-up code in dev auth: 123456

Press Ctrl+C to stop everything.
MSG

# Stop everything as soon as one app exits.
while :; do
  for entry in $NAMES; do
    pid="${entry#*:}"
    if ! kill -0 "$pid" 2>/dev/null; then
      echo "${entry%%:*} stopped; shutting down the others." >&2
      exit 1
    fi
  done
  sleep 2
done
