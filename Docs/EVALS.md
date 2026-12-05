# 🧪 Tests and evals

[← Back to README](../README.md) · [Setup](SETUP.md) · [Deploy](DEPLOY.md)

Run all commands from `Backend/`:

```bash
make test           # 32 tests, including the full offline case flow and portal chaos
make portal-eval    # 50 chaotic portal submissions (needs portal-mock on :8090)
make voice-eval     # synth golden utterances, mix crowd noise, run the voice eval (needs Vertex credentials)
```

## Reviewer feedback → evidence

| Feedback | How we prove it | Run |
|---|---|---|
| 🎙️ Reliable Tamil and Hinglish voice in crowded-centre noise | `Backend/evals/voice_eval.py`: 14 golden utterances × clean / 20 / 10 / 5 / 0 dB SNR crowd babble, streamed in real time through the production Live config. Reports entity accuracy, fallback rate and misses. Low start-of-speech sensitivity plus a browser noise-floor VAD stop crowd chatter from triggering barge-in. | `make voice-eval` |
| 🌐 Resilient portal form-filling with a human OTP fallback | `Backend/evals/portal_chaos_eval.py`: 50 submissions with random slow pages, renamed fields, session expiry and HTTP 5xx. **Latest local run: 98% success, 2% handed to the operator, p50 5.8 s.** The OTP always comes from the operator, and a wrong OTP is asked for again. | `make portal-eval` |
| ⏱️ Validated end-to-end latency | Every stage is timed (`voice.first_audio`, `tool.*`, `portal.step*`, `portal.otp_human_wait`) and exported to Cloud Trace. The console shows p50/p95 live, and the voice eval reports first-audio p50/p95 against the < 1 s target. | `/api/metrics` |

For the strongest evidence, put real counter recordings in `Backend/evals/audio/human/<id>.wav` and real crowd ambience in `Backend/evals/noise/`.

## Targets

These come from our unit model and are to be validated in a pilot.

| Metric | Manual today | With Vakriti |
|---|---|---|
| Operator time per application | 30–45 min | ~8 min |
| Applications per operator per day | ~5 | ~25 |
| Workflow steps automated | 0% | ~85% |
| Document / format rejections | High, found late | Caught before submission |
| Cases followed up | Rarely | 100% tracked |
| First audio latency | — | < 1 s |

Estimated running cost is about **₹11 per completed workflow** against a ₹30 price, a gross margin of about 60%.
