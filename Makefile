.PHONY: test portal-eval voice-eval dev
test:
	cd backend && uv run pytest -q
portal-eval:
	cd backend && uv run python ../evals/portal_chaos_eval.py --runs 50
voice-eval:
	cd backend && uv run python ../evals/synth.py && uv run python ../evals/noise_mix.py && uv run python ../evals/voice_eval.py
dev:
	./dev.sh
