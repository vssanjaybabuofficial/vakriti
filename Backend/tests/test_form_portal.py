"""M9: FormPortalAgent saves a DRAFT on a contract-shaped portal (in-test fake), never submits or pays, stays on the
portal origin, upserts an existing draft, and saves early when documents are missing. A second test drives the
real Portal service when it is importable (skipped otherwise)."""
import asyncio
import socket
import sys
from pathlib import Path
from types import SimpleNamespace

import httpx
import pytest
from fastapi import FastAPI, Request
from fastapi.responses import HTMLResponse, RedirectResponse

from app.agents.form_portal import FormPortalAgent
from app.docs.vault import Vault
from app.rules.registry import SchemeRegistry
from tests.conftest import start_server, stop_server

FACTS = {"beneficiary_name": "Murugesan", "ration_card_number": "ABCD123456", "district": "North District",
         "mobile": "9000000001", "hospital": "Lakeside Heart Centre", "package": "Cardiac CABG",
         "claim_amount": 120000.0}


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def fake_portal(scheme) -> tuple[FastAPI, dict]:
    """Contract section 4: #page-title, #f-<name>, #btn-next, #btn-save-draft, #draft-ref, delegated sessions."""
    app = FastAPI()
    st = {"drafts": {}, "hits": [], "n": 0}
    steps = scheme.portal["steps"]

    @app.middleware("http")
    async def log(request: Request, call_next):
        st["hits"].append(request.url.path)
        return await call_next(request)

    @app.get("/delegate/enter")
    async def enter(ticket: str):
        if ticket != "T-OK":
            return HTMLResponse("<h1 id='page-title'>Invalid</h1>", 403)
        r = RedirectResponse("/my", 303)
        r.set_cookie("sid", "delegate")
        return r

    @app.get("/my")
    async def my():
        return HTMLResponse("<h1 id='page-title'>My applications</h1>")

    def page(code: str, n: int, draft: str | None, saved: bool) -> str:
        step = steps[n - 1]
        values = st["drafts"].get(draft, {}).get("data", {}) if draft else {}
        rows = []
        for f in step.get("fields", []):
            fid = "" if f["name"] == "claim_amount" else f'id="f-{f["name"]}"'  # one field needs a label heal
            lid = f'f-{f["name"]}' if fid else "amt"
            rows.append(f'<label for="{lid}">{f["label"]}</label><input {fid or "id=amt"} name="{f["name"]}" '
                        f'value="{values.get(f["name"], "")}">')
        for u in step.get("uploads", []):
            rows.append(f'<label for="f-{u["name"]}">{u["label"]}</label>'
                        f'<input type="file" id="f-{u["name"]}" name="{u["name"]}">')
        extra = ""
        if n == len(steps) and draft:
            extra = (f'<a id="btn-pay" href="/pay/{draft}">Pay</a><a id="btn-submit" href="/submit/{draft}">Submit</a>')
        ref = f'<p>Saved: <span id="draft-ref">{draft}</span></p>' if saved and draft else ""
        return (f"<html><body><h1 id='page-title'>{step['title']}</h1>{ref}"
                f"<img src='http://198.51.100.7/tracker.png'><link rel='prefetch' href='/pay/prefetch'>"
                f"<form method='post' enctype='multipart/form-data' action='/services/{code}/apply'>"
                f"<input type='hidden' name='step' value='{n}'><input type='hidden' name='draft_ref' "
                f"value='{draft or ''}'>{''.join(rows)}"
                f"<button id='btn-next' name='action' value='next'>Next</button>"
                f"<button id='btn-save-draft' name='action' value='save'>Save draft</button></form>{extra}"
                "</body></html>")

    @app.get("/services/{code}/apply")
    async def apply_get(code: str, draft: str | None = None, step: int = 1, saved: int = 0):
        return HTMLResponse(page(code, step if draft else 1, draft, bool(saved)))

    @app.post("/services/{code}/apply")
    async def apply_post(code: str, request: Request):
        form = await request.form()
        n, ref = int(form["step"]), form.get("draft_ref") or None
        if ref is None:
            st["n"] += 1
            ref = f"DRF-{st['n']:04d}"
            st["drafts"][ref] = {"data": {}, "files": {}}
        d = st["drafts"][ref]
        for k, v in form.multi_items():
            if hasattr(v, "read"):
                if v.filename:
                    d["files"][k] = len(await v.read())
            elif k not in {"step", "draft_ref", "action"}:
                d["data"][k] = v
        target = min(n + 1, len(steps)) if form["action"] == "next" else n
        return RedirectResponse(f"/services/{code}/apply?draft={ref}&step={target}&saved=1", 303)

    for path in ("/pay/{rest:path}", "/submit/{rest:path}"):
        app.add_api_route(path, lambda rest: HTMLResponse("NO", 403), methods=["GET", "POST"])
    return app, st


@pytest.fixture
async def portal(tmp_path):
    reg = SchemeRegistry()
    scheme = reg.active("DHAS")
    app, state = fake_portal(scheme)
    port = free_port()
    server, task = await start_server(app, port)
    yield f"http://127.0.0.1:{port}", state, scheme
    await stop_server(server, task)


def documents(tmp_path, types):
    vault = Vault(bucket="", local_dir=str(tmp_path / "vault"))
    docs = [SimpleNamespace(doc_type=t, uri=vault.put(f"c/{t}.pdf", b"%PDF-1.4 demo " + t.encode(), "application/pdf"))
            for t in types]
    return vault, docs


class Client:
    def __init__(self):
        self.tickets = 0

    async def delegate_ticket(self, token):
        assert token == "access-1"
        self.tickets += 1
        return "T-OK"


ALL_DOCS = ["ration_card", "aadhaar", "hospital_estimate", "income_certificate"]


async def test_form_portal_agent_saves_draft_only(portal, tmp_path):
    base, state, scheme = portal
    vault, docs = documents(tmp_path, ALL_DOCS)
    agent = FormPortalAgent(scheme, base, vault, use_vision_heal=False)
    res = await agent.save_draft(FACTS, docs, "access-1", Client())
    ref = res["draft_ref"]
    assert ref == "DRF-0001" and res["portal_url"].endswith(f"/my/applications/{ref}")
    d = state["drafts"][ref]
    assert d["data"]["claim_amount"] == "120000" and d["data"]["hospital"] == "Lakeside Heart Centre"
    assert set(d["files"]) == {"doc_ration_card", "doc_aadhaar", "doc_hospital_estimate", "doc_income_certificate"}
    assert res["metrics"]["heals_label"] >= 1  # claim_amount had no #f- id
    # never submitted or paid, never left the portal origin
    assert not [p for p in state["hits"] if p.startswith(("/pay", "/submit"))]
    assert any("198.51.100.7" in u for u in agent.blocked) and any("/pay/" in u for u in agent.blocked)
    # repeating the save updates the same draft (upsert)
    again = await FormPortalAgent(scheme, base, vault, use_vision_heal=False).save_draft(
        {**FACTS, "claim_amount": 110000}, docs, "access-1", Client(), existing_ref=ref)
    assert again["draft_ref"] == ref and state["drafts"][ref]["data"]["claim_amount"] == "110000"
    assert len(state["drafts"]) == 1


async def test_missing_documents_save_early(portal, tmp_path):
    base, state, scheme = portal
    vault, docs = documents(tmp_path, ["aadhaar"])
    res = await FormPortalAgent(scheme, base, vault, use_vision_heal=False).save_draft(FACTS, docs, "access-1",
                                                                                      Client())
    d = state["drafts"][res["draft_ref"]]
    assert set(d["files"]) == {"doc_aadhaar"} and d["data"]["beneficiary_name"] == "Murugesan"


def test_agent_refuses_submit_and_pay_buttons():
    scheme = SchemeRegistry().active("DIC")
    agent = FormPortalAgent(scheme, "http://127.0.0.1:1", None, use_vision_heal=False)
    with pytest.raises(PermissionError):
        asyncio.run(agent._click(None, "#btn-submit"))
    with pytest.raises(PermissionError):
        asyncio.run(agent._click(None, "#btn-pay"))


# ---------------------------------------------------------------- the real Portal service (other builder)
PORTAL_ROOT = Path(__file__).resolve().parents[2] / "Portal"


def _csrf(html: str) -> str:
    import re

    m = re.search(r'name="csrf_token" value="([^"]+)"', html)
    assert m, "no csrf token on the page"
    return m.group(1)


async def test_against_real_portal_if_available(services, tmp_path):
    """Contract end to end against the real Portal: citizen login + OTP, OAuth2/PKCE consent, link completion,
    then the portal_draft job drives the FormPortalAgent through a delegated session and the draft is saved.
    Skips when the Portal package is not importable (it is built by another builder)."""
    import re
    from urllib.parse import parse_qs, urlparse

    # test_portal_resilience imports the prototype portal-mock as a top-level module also named `portal`
    shadowed = {k: sys.modules.pop(k) for k in list(sys.modules) if k == "portal" or k.startswith("portal.")}
    sys.path.insert(0, str(PORTAL_ROOT))
    try:
        from portal.main import create_app  # type: ignore[import-not-found]
        from portal.settings import Settings as PortalSettings  # type: ignore[import-not-found]
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Portal not importable: {exc}")
    finally:
        sys.path.remove(str(PORTAL_ROOT))
        for k in [k for k in sys.modules if k == "portal" or k.startswith("portal.")]:
            sys.modules.pop(k)
        sys.modules.update(shadowed)
    port = free_port()
    base = f"http://127.0.0.1:{port}"
    try:
        settings = PortalSettings(env="local", base_url=base, database_url=f"sqlite+aiosqlite:///{tmp_path}/p.db",
                                  upload_dir=str(tmp_path / "uploads"), jwt_key_file=str(tmp_path / "jwt.pem"),
                                  vakriti_webhook_url="http://127.0.0.1:9/none", dev_otp=True,
                                  rate_limit_per_min=1000)
        portal_app = create_app(settings)
    except Exception as exc:  # noqa: BLE001
        pytest.skip(f"Portal could not be configured: {exc}")
    server, task = await start_server(portal_app, port)
    try:

        from app.portal_client.client import PortalClient
        from tests.test_drafts import ready_case

        services.portal_links.client = PortalClient(base, "vakriti-assistant", "dev-portal-client-secret")
        user, client, case = await ready_case(services, link=False)
        start = await services.portal_links.start(user.id, client.id, "http://localhost:5173/portal-linked")

        async with httpx.AsyncClient(base_url=base, follow_redirects=False) as http:
            page = await http.get("/login")
            r = await http.post("/login", data={"mobile": "9000000001", "password": "demo1234",
                                                "csrf_token": _csrf(page.text), "next": ""})
            assert r.status_code == 303, r.text[:300]
            page = await http.get("/login/otp")
            otp = (await http.get("/dev/otp-latest")).json()["otp"]
            r = await http.post("/login/otp", data={"otp": otp, "csrf_token": _csrf(page.text)})
            assert r.status_code == 303, r.text[:300]
            consent = await http.get(start["authorize_url"].replace(base, ""))
            assert consent.status_code == 200 and "never submit" in consent.text.lower()
            form = dict(re.findall(r'<input type="hidden" name="([^"]+)" value="([^"]*)"', consent.text))
            r = await http.post("/oauth/authorize", data={**form, "decision": "allow"})
            assert r.status_code in (302, 303), r.text[:300]
            q = {k: v[0] for k, v in parse_qs(urlparse(r.headers["location"]).query).items()}
        link = await services.portal_links.complete(user.id, q["code"], q["state"])
        assert link.status == "active"

        services.drafts.s.portal_base_url = base  # the agent browses the same Portal
        data = await services.drafts.propose(case.id, user, "en")
        await services.guardian.confirm(data["proposal_id"], True, language="en")
        await services.guardian.commit_now(data["proposal_id"])
        assert await services.worker.run_pending()
        case = await services.repo.get_case(case.id)
        assert case.status == "draft_saved", case.status
        draft = await services.drafts.draft_for(case.id)
        assert re.match(r"^DRF-", draft.draft_ref)
        apps = await services.portal_links.client.applications(await services.portal_links.access_token(link))
        mine = next(a for a in apps if a["draft_ref"] == draft.draft_ref)
        assert mine["state"] == "draft" and mine["service_code"] == "DHAS" and not mine.get("arn")
    finally:
        await stop_server(server, task)
