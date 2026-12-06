# Vakriti 2.0: one Makefile for the whole repo.
#   make setup     install everything (Python for Backend + Portal, npm for web + mobile, Chromium)
#   make dev       run portal :8090, API :8080 and web :5173 (Ctrl+C stops all)
#   make pitch     the same on a fresh, empty demo database each run (for demos and rehearsals)
#   make test      backend, portal, web and mobile tests
#   make lint      ruff (Backend, Portal), eslint (web), expo lint + tsc (mobile)
#   make e2e       the cross-app end-to-end suite in e2e/ (Backend venv; starts its own servers)
# uv is found on PATH; otherwise run e.g. `make UV=/path/to/uv test` or export UV.
UV ?= $(or $(shell command -v uv 2>/dev/null),uv)
NPM ?= npm
# Python with Playwright, used by the live suites (e2e/, Frontend/e2e/smoke.py). Created by `make setup`.
BACKEND_PY ?= Backend/.venv/bin/python
E2E_ARGS ?=

.PHONY: help setup setup-backend setup-portal setup-web setup-mobile dev \
        pitch test test-backend test-portal test-web test-mobile \
        lint lint-backend lint-portal lint-web lint-mobile \
        build-web mobile-verify migrate check-scripts bootstrap deploy e2e web-smoke mobile-live

help:
	@echo "make setup | dev | pitch | test | lint | build-web | mobile-verify | migrate | check-scripts"
	@echo "make e2e | web-smoke | mobile-live   (live suites; see Docs/EVALS.md)"
	@echo "make bootstrap PROJECT_ID=... | make deploy PROJECT_ID=...   (Google Cloud; see Docs/DEPLOY.md)"

# ------------------------------------------------------------------ install
setup: setup-backend setup-portal setup-web setup-mobile

setup-backend:
	cd Backend && $(UV) sync
	cd Backend && $(UV) run playwright install chromium

setup-portal:
	cd Portal && $(UV) sync

setup-web:
	cd Frontend && $(NPM) install

setup-mobile:
	cd Mobile && $(NPM) install

# ------------------------------------------------------------------ run
dev:
	UV="$(UV)" ./dev.sh

# Demos and rehearsals: start from empty data every time, in separate files (Backend/pitch.db, Portal/pitch.db), so
# your normal dev data is untouched and earlier rehearsals can't trip the duplicate-beneficiary/document checks.
pitch:
	rm -f Backend/pitch.db Portal/pitch.db
	VAKRITI_DATABASE_URL=sqlite+aiosqlite:///./pitch.db PORTAL_DATABASE_URL=sqlite+aiosqlite:///./pitch.db \
	  UV="$(UV)" ./dev.sh

migrate:
	cd Backend && $(UV) run python infra/migrate.py

# ------------------------------------------------------------------ tests
test: test-backend test-portal test-web test-mobile

test-backend:
	cd Backend && $(UV) run pytest -q

test-portal:
	cd Portal && $(UV) run pytest -q

test-web:
	cd Frontend && $(NPM) test

test-mobile:
	cd Mobile && $(NPM) test -- --ci

# ------------------------------------------------------------------ lint
lint: lint-backend lint-portal lint-web lint-mobile

lint-backend:
	cd Backend && $(UV) run ruff check .

lint-portal:
	cd Portal && $(UV) run ruff check .

lint-web:
	cd Frontend && $(NPM) run lint

lint-mobile:
	cd Mobile && $(NPM) run lint && $(NPM) run typecheck

# ------------------------------------------------------------------ builds
build-web:
	cd Frontend && $(NPM) run build

mobile-verify:
	cd Mobile && $(NPM) run verify

# ------------------------------------------------------------------ live suites (need running or startable servers)
# e2e/: the cross-app suite (portal + API + web, offline). Pass options with E2E_ARGS="...".
e2e:
	@test -x "$(BACKEND_PY)" || { echo "$(BACKEND_PY) not found: run make setup"; exit 1; }
	@ls e2e/*.py >/dev/null 2>&1 || { echo "e2e/ has no tests yet"; exit 1; }
	@if [ -f e2e/run.py ]; then echo "$(BACKEND_PY) e2e/run.py $(E2E_ARGS)"; "$(BACKEND_PY)" e2e/run.py $(E2E_ARGS); \
	  else echo "$(BACKEND_PY) -m pytest -q e2e $(E2E_ARGS)"; "$(BACKEND_PY)" -m pytest -q e2e $(E2E_ARGS); fi

# Web smoke test in headless Chromium against servers that are already running (make dev). Override the URLs
# with SMOKE_ARGS="--web http://localhost:5173 --api http://localhost:8080 --portal http://localhost:8090".
SMOKE_ARGS ?= --web http://localhost:5173 --api http://localhost:8080 --portal http://localhost:8090
web-smoke:
	"$(BACKEND_PY)" Frontend/e2e/smoke.py $(SMOKE_ARGS)

# Mobile API contract test against a running backend (MOBILE_LIVE_API, default http://localhost:8080).
mobile-live:
	cd Mobile && $(NPM) run test:live

# ------------------------------------------------------------------ scripts and cloud
check-scripts:
	@for f in dev.sh Backend/dev.sh Backend/infra/*.sh; do bash -n "$$f" && echo "bash -n ok: $$f" || exit 1; done
	@if command -v shellcheck >/dev/null; then shellcheck dev.sh Backend/dev.sh Backend/infra/*.sh; \
	  else echo "shellcheck not installed (brew install shellcheck): skipped"; fi

bootstrap:
	@test -n "$(PROJECT_ID)" || { echo "usage: make bootstrap PROJECT_ID=my-project"; exit 1; }
	PROJECT_ID="$(PROJECT_ID)" ./Backend/infra/bootstrap.sh

deploy:
	@test -n "$(PROJECT_ID)" || { echo "usage: make deploy PROJECT_ID=my-project"; exit 1; }
	PROJECT_ID="$(PROJECT_ID)" ./Backend/infra/deploy.sh
