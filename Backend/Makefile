.PHONY: test portal-eval voice-eval dev
test:
	uv run pytest -q
portal-eval:
	uv run python evals/portal_chaos_eval.py --runs 50
voice-eval:
	uv run python evals/synth.py && uv run python evals/noise_mix.py && uv run python evals/voice_eval.py
dev:
	./dev.sh
