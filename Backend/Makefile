# Backend-only shortcuts. For everything (portal, web, mobile) use the Makefile at the repo root.
UV ?= $(or $(shell command -v uv 2>/dev/null),uv)

.PHONY: test lint migrate dev portal-mock portal-eval voice-eval
test:
	$(UV) run pytest -q
lint:
	$(UV) run ruff check .
migrate:            ## alembic upgrade head (plus pgvector on Postgres) on VAKRITI_DATABASE_URL
	$(UV) run python infra/migrate.py
dev:                ## portal :8090 + API :8080 + web :5173 (runs ../dev.sh)
	./dev.sh
portal-mock:        ## the OLD CMCHIS mock portal on :8090, only for the legacy portal-eval below
	cd portal-mock && $(UV) run --project .. uvicorn portal:app --port 8090
portal-eval:        ## legacy: final-submit chaos eval against portal-mock (needs `make portal-mock` running)
	$(UV) run python evals/portal_chaos_eval.py --runs 50
voice-eval:
	$(UV) run python evals/synth.py && $(UV) run python evals/noise_mix.py && $(UV) run python evals/voice_eval.py
