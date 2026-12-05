"""Reviewer item 2: portal resilience. Runs N submissions against the mock portal with random chaos.

Usage (portal-mock running on :8090):  cd backend && uv run python ../evals/portal_chaos_eval.py --runs 50
"""
from __future__ import annotations

import argparse
import asyncio
import json
import random
import statistics
import sys
import time
from pathlib import Path
from types import SimpleNamespace

import httpx

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "backend"))
from app.agents.portal import CmchisPortalAgent, PortalGaveUp
from app.docs.vault import Vault

MODES = ["slow", "rename", "error", "expire"]


def make_case(vault: Vault) -> SimpleNamespace:
    docs = {}
    for d in ["ration_card", "aadhaar", "hospital_estimate", "income_certificate"]:
        docs[d] = {"status": "verified", "uri": vault.put(f"eval/{d}.pdf", b"%PDF-1.4 eval", "application/pdf")}
    facts = {"beneficiary_name": "Murugesan", "ration_card_number": "333012345678", "hospital": "Rajiv Gandhi GH",
             "package": "Cardiac CABG", "claim_amount": 120000, "phone": "9876543210"}
    return SimpleNamespace(id="EVAL", facts=facts, documents=docs)


async def main(url: str, runs: int, rate: float, seed: int, vision: bool) -> dict:
    rnd = random.Random(seed)
    vault = Vault(bucket="", local_dir="/tmp/vakriti-eval-vault")
    rows = []
    async with httpx.AsyncClient() as http:
        for i in range(runs):
            modes = [m for m in MODES if rnd.random() < 0.5]
            await http.post(f"{url}/dev/chaos", json={"modes": modes, "rate": rate, "seed": seed + i})

            async def otp() -> str:
                return (await http.get(f"{url}/dev/otp-latest")).json()["otp"]

            agent = CmchisPortalAgent(url, vault, use_vision_heal=vision)
            t0 = time.perf_counter()
            try:
                res = await agent.submit(make_case(vault), otp, lambda e: None)
                ok, err = True, ""
            except PortalGaveUp as exc:
                res, ok, err = agent.metrics, False, str(exc)
            rows.append({"run": i, "modes": modes, "ok": ok, "secs": round(time.perf_counter() - t0, 2),
                         "retries": res.get("retries", 0), "restarts": res.get("restarts", 0),
                         "heals_label": res.get("heals_label", 0), "heals_vision": res.get("heals_vision", 0),
                         "error": err})
            print(json.dumps(rows[-1]))
        await http.post(f"{url}/dev/chaos", json={"modes": []})
    ok = [r for r in rows if r["ok"]]
    summary = {
        "runs": runs, "chaos_rate": rate,
        "success_rate": round(len(ok) / runs, 3),
        "human_fallback_rate": round(1 - len(ok) / runs, 3),
        "mean_retries": round(statistics.mean(r["retries"] for r in rows), 2),
        "mean_restarts": round(statistics.mean(r["restarts"] for r in rows), 2),
        "p50_secs": statistics.median(r["secs"] for r in ok) if ok else None,
        "p95_secs": sorted(r["secs"] for r in ok)[int(0.95 * (len(ok) - 1))] if ok else None,
    }
    out = Path(__file__).parent / "results"
    out.mkdir(exist_ok=True)
    (out / "portal_chaos.json").write_text(json.dumps({"summary": summary, "runs": rows}, indent=2))
    print("SUMMARY", json.dumps(summary))
    return summary


if __name__ == "__main__":
    p = argparse.ArgumentParser()
    p.add_argument("--url", default="http://localhost:8090")
    p.add_argument("--runs", type=int, default=50)
    p.add_argument("--rate", type=float, default=0.2)
    p.add_argument("--seed", type=int, default=42)
    p.add_argument("--vision", action="store_true", help="enable Gemini vision self-heal (needs credentials)")
    a = p.parse_args()
    asyncio.run(main(a.url, a.runs, a.rate, a.seed, a.vision))
