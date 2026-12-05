"""Integration: Playwright portal agent vs the mock portal under each chaos mode (no Gemini needed)."""
import asyncio
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
import uvicorn

from app.agents.portal import CmchisPortalAgent
from app.docs.vault import Vault

PORTAL_DIR = Path(__file__).resolve().parents[1] / "portal-mock"


def _free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


@pytest.fixture
async def portal_url():
    sys.path.insert(0, str(PORTAL_DIR))
    import portal  # type: ignore[import-not-found]

    port = _free_port()
    server = uvicorn.Server(uvicorn.Config(portal.app, port=port, log_level="warning"))
    task = asyncio.create_task(server.serve())
    while not server.started:
        await asyncio.sleep(0.05)
    yield f"http://127.0.0.1:{port}"
    server.should_exit = True
    await task


def _case(tmp_path):
    vault = Vault(bucket="", local_dir=str(tmp_path / "vault"))
    docs = {}
    for d in ["ration_card", "aadhaar", "hospital_estimate", "income_certificate"]:
        uri = vault.put(f"C1/{d}.pdf", b"%PDF-1.4 test", "application/pdf")
        docs[d] = {"status": "verified", "uri": uri}
    facts = {"beneficiary_name": "Murugesan", "ration_card_number": "333012345678", "hospital": "Rajiv Gandhi GH",
             "package": "Cardiac CABG", "claim_amount": 120000, "phone": "9876543210"}
    return SimpleNamespace(id="C1", facts=facts, documents=docs), vault


async def _otp_from(url):
    async def provider():
        async with httpx.AsyncClient() as http:
            return (await http.get(f"{url}/dev/otp-latest")).json()["otp"]
    return provider


@pytest.mark.parametrize("modes", [[], ["rename"], ["error"], ["expire"], ["slow", "rename", "error", "expire"]])
async def test_submit_survives_chaos(portal_url, tmp_path, modes):
    async with httpx.AsyncClient() as http:
        await http.post(f"{portal_url}/dev/chaos", json={"modes": modes, "rate": 0.1, "seed": 7})
    case, vault = _case(tmp_path)
    agent = CmchisPortalAgent(portal_url, vault, use_vision_heal=False, max_flow_restarts=6)
    events = []
    result = await agent.submit(case, await _otp_from(portal_url), events.append)
    assert result["arn"].startswith("TN-CMC-2026-")
    if "rename" in modes:
        assert result["heals_label"] > 0
    status = await agent.check_status(result["arn"])
    assert status["status"] == "submitted"


async def test_wrong_otp_then_right(portal_url, tmp_path):
    async with httpx.AsyncClient() as http:
        await http.post(f"{portal_url}/dev/chaos", json={"modes": []})
    case, vault = _case(tmp_path)
    agent = CmchisPortalAgent(portal_url, vault, use_vision_heal=False)
    calls = {"n": 0}
    real = await _otp_from(portal_url)

    async def provider():
        calls["n"] += 1
        return "000000" if calls["n"] == 1 else await real()

    events = []
    result = await agent.submit(case, provider, events.append)
    assert result["arn"] and calls["n"] == 2
    assert any(e["event"] == "otp_invalid" for e in events)
