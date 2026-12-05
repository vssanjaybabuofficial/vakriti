"""Reviewer items 1 + 3: Tamil/Hinglish voice accuracy under crowd noise, and end-to-end latency.

For every clip x condition (clean, snr20..snr0) it streams audio in real time into a Gemini Live session
configured exactly like production, then measures:
  - entity accuracy: intake extraction from the Live input transcription vs. golden `expect`
  - fallback rate: expected entities missing / below confidence threshold (-> ask again / operator types)
  - latency: end of citizen speech -> first audio byte from Vakriti; extraction time
Writes Backend/evals/results/voice_eval.json and Backend/evals/report.md; optionally streams rows to BigQuery (--bq).

cd Backend && uv run python evals/voice_eval.py --conditions clean snr20 snr10 snr5 snr0
"""
from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from collections import defaultdict
from pathlib import Path

import numpy as np
import yaml
from google.genai import types

ROOT = Path(__file__).parent
sys.path.insert(0, str(ROOT.parent / "backend"))
sys.path.insert(0, str(ROOT))
from audio_utils import SR, read_wav

from app.agents import intake
from app.config import get_settings
from app.docs.names import name_similarity
from app.gemini import live_client
from app.voice.bridge import live_config

CHUNK = 1600  # 100 ms


def score(expect: dict, facts: dict, conf: dict, threshold: float) -> dict:
    hits, fallbacks = 0, 0
    detail = {}
    for k, want in expect.items():
        got = facts.get(k)
        if got is None or conf.get(k, 0) < threshold:
            fallbacks += 1
            detail[k] = {"want": want, "got": got, "ok": False, "fallback": True}
            continue
        if k == "beneficiary_name":
            ok = name_similarity(str(want), str(got)) >= 0.92
        elif isinstance(want, int | float):
            ok = abs(float(got) - float(want)) < 1
        else:
            ok = " ".join(str(want).lower().split()) in " ".join(str(got).lower().split())
        hits += ok
        detail[k] = {"want": want, "got": got, "ok": bool(ok), "fallback": False}
    return {"n": len(expect), "correct": hits, "fallbacks": fallbacks, "detail": detail}


async def run_clip(path: Path, utt: dict, cond: str, sem: asyncio.Semaphore) -> dict:
    s = get_settings()
    audio = read_wav(path)
    pcm = (np.clip(audio, -1, 1) * 32767).astype(np.int16).tobytes()
    speech_end_s = (len(audio) - SR) / SR  # clips are padded with 1 s trailing silence
    async with sem:
        transcript, first_audio_ms, tool_calls = [], None, 0
        async with live_client().aio.live.connect(model=s.live_model, config=live_config()) as session:
            t0 = time.perf_counter()

            async def send():
                for i in range(0, len(pcm), CHUNK * 2):
                    await session.send_realtime_input(audio=types.Blob(data=pcm[i:i + CHUNK * 2],
                                                                       mime_type="audio/pcm;rate=16000"))
                    await asyncio.sleep(0.1)  # real time

            sender = asyncio.create_task(send())
            deadline = t0 + speech_end_s + 12
            try:
                while time.perf_counter() < deadline:
                    async for msg in session.receive():
                        sc = msg.server_content
                        if msg.tool_call:
                            tool_calls += 1
                            await session.send_tool_response(function_responses=[
                                types.FunctionResponse(id=fc.id, name=fc.name, response={"result": {"ok": True}})
                                for fc in msg.tool_call.function_calls or []])
                        if sc and sc.input_transcription and sc.input_transcription.text:
                            transcript.append(sc.input_transcription.text)
                        if (sc and sc.model_turn and first_audio_ms is None
                                and any(p.inline_data for p in sc.model_turn.parts or [])):
                            first_audio_ms = (time.perf_counter() - t0 - speech_end_s) * 1000
                        if first_audio_ms is not None and sc and sc.turn_complete:
                            raise StopAsyncIteration
                        if time.perf_counter() > deadline:
                            raise StopAsyncIteration
            except StopAsyncIteration:
                pass
            finally:
                sender.cancel()
    heard = "".join(transcript).strip()
    t1 = time.perf_counter()
    res = await intake.extract(f"Citizen: {heard}", {})
    extract_ms = (time.perf_counter() - t1) * 1000
    facts, conf, _ = intake.validate_facts(res)
    sc = score(utt["expect"], facts, conf, get_settings().low_confidence_threshold)
    return {"id": utt["id"], "lang": utt["lang"], "cond": cond, "heard": heard, "facts": facts,
            "first_audio_ms": round(first_audio_ms) if first_audio_ms is not None else None,
            "extract_ms": round(extract_ms), "tool_calls": tool_calls, **sc}


def pct(xs: list[float], q: float) -> float | None:
    xs = sorted(x for x in xs if x is not None)
    return round(xs[min(len(xs) - 1, int(q * (len(xs) - 1)))]) if xs else None


def report(rows: list[dict]) -> str:
    groups: dict[tuple[str, str], list[dict]] = defaultdict(list)
    for r in rows:
        family = "Tamil/Tanglish" if r["lang"].startswith("ta") else "Hindi/Hinglish" if r["lang"].startswith("hi") else "English"
        groups[(family, r["cond"])].append(r)
    out = ["# Vakriti voice robustness report", "",
           "| Language | Condition | Clips | Entity accuracy | Fallback rate | First audio p50 / p95 (ms) |",
           "|---|---|---|---|---|---|"]
    for (fam, cond), rs in sorted(groups.items()):
        n = sum(r["n"] for r in rs)
        acc = sum(r["correct"] for r in rs) / n
        fb = sum(r["fallbacks"] for r in rs) / n
        lat = [r["first_audio_ms"] for r in rs]
        out.append(f"| {fam} | {cond} | {len(rs)} | {acc:.0%} | {fb:.0%} | {pct(lat, .5)} / {pct(lat, .95)} |")
    allat = [r["first_audio_ms"] for r in rows]
    ext = [r["extract_ms"] for r in rows]
    out += ["", f"Overall first audio p50/p95: {pct(allat, .5)} / {pct(allat, .95)} ms (target < 1000 ms).",
            f"Intake extraction p50/p95: {pct(ext, .5)} / {pct(ext, .95)} ms.",
            "", ("Fallback = entity not recovered with enough confidence; production asks once more, then the "
                 "operator types it (never silently guessed)."),
            "", "Misses:"]
    for r in rows:
        for k, d in r["detail"].items():
            if not d["ok"]:
                out.append(f"- {r['id']} [{r['cond']}] {k}: want {d['want']!r}, got {d['got']!r} — heard: {r['heard'][:90]!r}")
    return "\n".join(out)


async def main(conditions: list[str], concurrency: int, bq: str | None) -> None:
    utts = {u["id"]: u for u in yaml.safe_load((ROOT / "golden/utterances.yaml").read_text())}
    sem = asyncio.Semaphore(concurrency)
    jobs = []
    for cond in conditions:
        for path in sorted((ROOT / "audio/mixed" / cond).glob("*.wav")):
            if path.stem in utts:
                jobs.append(run_clip(path, utts[path.stem], cond, sem))
    if not jobs:
        sys.exit("no mixed audio: run synth.py and noise_mix.py first")
    rows = []
    for coro in asyncio.as_completed(jobs):
        try:
            r = await coro
            rows.append(r)
            print(f"{r['id']:5} {r['cond']:6} {r['correct']}/{r['n']} fa={r['first_audio_ms']}ms  {r['heard'][:60]}")
        except Exception as exc:  # noqa: BLE001
            print("clip failed:", exc)
    (ROOT / "results").mkdir(exist_ok=True)
    (ROOT / "results/voice_eval.json").write_text(json.dumps(rows, indent=2, ensure_ascii=False))
    (ROOT / "report.md").write_text(report(rows))
    print(report(rows))
    if bq:
        from google.cloud import bigquery  # type: ignore[import-not-found]
        errors = bigquery.Client().insert_rows_json(bq, [{**r, "detail": json.dumps(r["detail"]),
                                                          "facts": json.dumps(r["facts"])} for r in rows])
        print("bigquery errors:", errors or "none")


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--conditions", nargs="+", default=["clean", "snr20", "snr10", "snr5", "snr0"])
    p.add_argument("--concurrency", type=int, default=3)
    p.add_argument("--bq", help="BigQuery table id project.dataset.voice_eval")
    a = p.parse_args()
    asyncio.run(main(a.conditions, a.concurrency, a.bq))
