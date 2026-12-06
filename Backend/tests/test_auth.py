"""M3/M18: dev login, role matrix and scopes, cross-user 403, WebSocket first-frame auth, rate limits, quotas,
step-up, blocked accounts, task auth, id probing and new-device notice."""
import pytest
from sqlalchemy import select

from app.store.entities import Flag, PortalLink
from tests.conftest import AsgiWebSocket, hdr, login, reset_settings


# ---------------------------------------------------------------- dev login
async def test_dev_login_issues_token_and_creates_self_client(api):
    h = await login(api, "citizen")
    me = (await api.get("/api/me", headers=hdr(h))).json()
    assert me["role"] == "citizen" and me["phone"] == "+919000000001" and me["self_client_id"]
    assert set(me) == {"id", "role", "name", "phone", "email", "language", "district_id", "csc_id", "status",
                       "self_client_id"}
    again = await login(api, "citizen")  # same phone -> same account, same self client
    assert again["_user"]["id"] == me["id"] and again["_user"]["self_client_id"] == me["self_client_id"]


async def test_dev_login_validation(api):
    assert (await api.post("/api/dev/login", json={"role": "wizard"})).status_code == 422
    assert (await api.post("/api/dev/login", json={"role": "citizen", "phone": "12"})).status_code == 422
    r = await api.post("/api/dev/login", json={"role": "csc_operator", "email": "x@demo.local", "csc_id": "NOPE"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_csc"
    op = await login(api, "csc_operator")
    assert op["_user"]["district_id"] == "D-NORTH"  # taken from the CSC centre
    r = await api.post("/api/dev/login", json={"role": "platform_admin", "email": "op1@demo.local"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "role_mismatch"


async def test_missing_or_bad_token_is_401(api):
    assert (await api.get("/api/me")).status_code == 401
    r = await api.get("/api/me", headers={"Authorization": "Bearer not-a-jwt"})
    assert r.status_code == 401 and r.json()["detail"]["code"] == "unauthenticated"
    assert (await api.get("/healthz")).status_code == 200  # public
    assert (await api.get("/api/schemes")).status_code == 200  # public


async def test_dev_login_disabled_in_firebase_mode(api, monkeypatch):
    monkeypatch.setenv("VAKRITI_AUTH_MODE", "firebase")
    reset_settings()
    r = await api.post("/api/dev/login", json={"role": "citizen", "phone": "+919000000001"})
    assert r.status_code == 404


def test_dev_or_open_auth_refused_outside_local(monkeypatch):
    from app.config import Settings

    with pytest.raises(RuntimeError):
        Settings(env="prod", auth_mode="dev").auth_mode_resolved()
    with pytest.raises(RuntimeError):
        Settings(env="staging", auth_mode="none").auth_mode_resolved()
    assert Settings(env="prod").auth_mode_resolved() == "firebase"
    assert Settings(env="local").auth_mode_resolved() == "dev"


# ---------------------------------------------------------------- role matrix and scopes
async def _citizen_case(api, h) -> str:
    me = (await api.get("/api/me", headers=hdr(h))).json()
    r = await api.post("/api/cases", headers=hdr(h), json={"client_id": me["self_client_id"], "scheme": "DEP"})
    assert r.status_code == 200, r.text
    return r.json()["id"]


async def test_cross_user_access_is_403(api):
    alice = await login(api, "citizen", phone="+919000000001")
    bob = await login(api, "citizen", phone="+919000000002")
    case_id = await _citizen_case(api, alice)
    alice_client = alice["_user"]["self_client_id"]
    assert (await api.get(f"/api/cases/{case_id}", headers=hdr(alice))).status_code == 200
    for path in (f"/api/cases/{case_id}", f"/api/cases/{case_id}/timeline", f"/api/clients/{alice_client}",
                 f"/api/consents?client_id={alice_client}", f"/api/conversations?client_id={alice_client}",
                 f"/api/portal-links?client_id={alice_client}"):
        r = await api.get(path, headers=hdr(bob))
        assert r.status_code == 403, path
        assert r.json()["detail"]["code"] == "forbidden"
    r = await api.post("/api/conversations", headers=hdr(bob), json={"case_id": case_id})
    assert r.status_code == 403
    r = await api.post("/api/consents", headers=hdr(bob), json={"client_id": alice_client, "purpose": "assist",
                                                                 "granted": True})
    assert r.status_code == 403
    assert (await api.get("/api/cases/NOPE", headers=hdr(bob))).status_code == 404
    # bob's own list never shows alice's case
    assert case_id not in {c["id"] for c in (await api.get("/api/cases", headers=hdr(bob))).json()}


async def test_role_matrix(api):
    citizen = await login(api, "citizen")
    op_n = await login(api, "csc_operator")
    op_s = await login(api, "csc_operator", email="op2@demo.local", csc_id="CSC-S-001")
    off_n = await login(api, "district_officer")
    off_s = await login(api, "district_officer", email="officer.south@demo.local", district_id="D-SOUTH")
    admin = await login(api, "platform_admin")

    # clients: only staff list; only operators (and admin) create
    assert (await api.get("/api/clients", headers=hdr(citizen))).status_code == 403
    assert (await api.post("/api/clients", headers=hdr(citizen), json={"name": "X"})).status_code == 403
    assert (await api.post("/api/clients", headers=hdr(off_n), json={"name": "X"})).status_code == 403
    r = await api.post("/api/clients", headers=hdr(op_n), json={"name": "Lakshmi", "phone": "9000000099"})
    assert r.status_code == 200
    client = r.json()
    assert client["csc_id"] == "CSC-N-001" and client["district_id"] == "D-NORTH"

    # scope: same CSC / same district / admin -> allowed; other CSC / other district -> 403
    expect = {"op_n": 200, "op_s": 403, "off_n": 200, "off_s": 403, "admin": 200, "citizen": 403}
    users = {"op_n": op_n, "op_s": op_s, "off_n": off_n, "off_s": off_s, "admin": admin, "citizen": citizen}
    for name, h in users.items():
        r = await api.get(f"/api/clients/{client['id']}", headers=hdr(h))
        assert r.status_code == expect[name], name
    listed = {name: [c["id"] for c in (await api.get("/api/clients", headers=hdr(h))).json()]
              for name, h in users.items() if name != "citizen"}
    assert client["id"] in listed["op_n"] and client["id"] in listed["off_n"] and client["id"] in listed["admin"]
    assert client["id"] not in listed["op_s"] and client["id"] not in listed["off_s"]

    # operator case for the walk-in client; clear-hold is staff-only
    r = await api.post("/api/cases", headers=hdr(op_n), json={"client_id": client["id"], "scheme": "DIC"})
    case_id = r.json()["id"]
    r = await api.post(f"/api/cases/{case_id}/clear-hold", headers=hdr(citizen), json={"note": "x"})
    assert r.status_code == 403
    r = await api.post(f"/api/cases/{case_id}/clear-hold", headers=hdr(op_s), json={"note": "x"})
    assert r.status_code == 403
    r = await api.post(f"/api/cases/{case_id}/clear-hold", headers=hdr(op_n), json={"note": "x"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_on_hold"
    # cross-tenant prototype console endpoints: platform admins only
    assert (await api.get("/api/metrics", headers=hdr(citizen))).status_code == 403
    assert (await api.get("/api/metrics", headers=hdr(op_n))).status_code == 403
    assert (await api.get("/api/metrics", headers=hdr(admin))).status_code == 200


async def test_legacy_open_mode(api, monkeypatch):
    """VAKRITI_AUTH_MODE=none switches back to the prototype's open API (local only)."""
    monkeypatch.setenv("VAKRITI_AUTH_MODE", "none")
    reset_settings()
    r = await api.post("/api/cases")
    assert r.status_code == 200 and r.json()["id"]
    assert (await api.get("/api/cases")).status_code == 200
    assert (await api.get(f"/api/cases/{r.json()['id']}/events")).json()["chain_valid"] is True


# ---------------------------------------------------------------- websocket first-frame auth
async def test_websocket_first_frame_auth(api):
    from app.main import app

    owner = await login(api, "citizen", phone="+919000000001")
    other = await login(api, "citizen", phone="+919000000002")
    case_id = await _citizen_case(api, owner)
    token = owner["Authorization"].split()[1]

    async def attempt(first_frame, path=f"/ws/events/{case_id}", query=""):
        ws = AsgiWebSocket(app, path, query)
        assert (await ws.connect())["type"] == "websocket.accept"
        if first_frame is not None:
            await ws.send_json(first_frame)
        msgs = [await ws.receive()]
        if msgs[0].get("type") == "auth_ok":
            msgs.append(await ws.receive() if first_frame.get("token") != token else {})
        await ws.disconnect()
        return msgs

    assert await attempt({"type": "hello"}) == [{"close": 4401}]  # not an auth frame
    assert await attempt({"type": "auth", "token": "garbage"}) == [{"close": 4401}]  # invalid token
    ok, closed = await attempt({"type": "auth", "token": other["Authorization"].split()[1]})
    assert ok["type"] == "auth_ok" and closed == {"close": 4403}  # valid token, someone else's case
    ok, _ = await attempt({"type": "auth", "token": token})
    assert ok["type"] == "auth_ok" and ok["user"]["role"] == "citizen"
    assert await attempt(None, "/ws/ivr") == [{"close": 4401}]  # Twilio stream without the shared key


# ---------------------------------------------------------------- rate limits, quotas, blocks, probing
async def test_rate_limit_returns_429(api, monkeypatch):
    from app.auth import deps

    h = await login(api, "citizen")
    monkeypatch.setattr(deps, "limiter", deps.RateLimiter(5))
    codes = [(await api.get("/api/me", headers=hdr(h))).status_code for _ in range(7)]
    assert codes[:5] == [200] * 5 and codes[5:] == [429, 429]
    r = await api.get("/api/me", headers=hdr(h))
    assert r.json()["detail"]["code"] == "rate_limited"


async def test_daily_message_quota(api, monkeypatch):
    monkeypatch.setenv("VAKRITI_QUOTA_MESSAGES_PER_DAY", "1")
    reset_settings()
    h = await login(api, "citizen")
    cid = h["_user"]["self_client_id"]
    await api.post("/api/consents", headers=hdr(h), json={"client_id": cid, "purpose": "assist", "granted": True})
    conv = (await api.post("/api/conversations", headers=hdr(h), json={})).json()
    assert (await api.post(f"/api/conversations/{conv['id']}/messages", headers=hdr(h),
                           json={"text": "hello"})).status_code == 200
    r = await api.post(f"/api/conversations/{conv['id']}/messages", headers=hdr(h), json={"text": "hello again"})
    assert r.status_code == 429 and r.json()["detail"]["code"] == "quota_exceeded"


async def test_blocked_account_is_refused(api, services):
    h = await login(api, "citizen")
    await services.users.block(h["_user"]["id"], "fraud ring", None)
    r = await api.get("/api/me", headers=hdr(h))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "account_blocked"
    r = await api.post("/api/dev/login", json={"role": "citizen", "phone": "+919000000001"})
    assert r.status_code == 403


async def test_id_probing_is_flagged(api, services, monkeypatch):
    from app.auth import deps

    monkeypatch.setattr(deps, "probes", deps.ProbeDetector(3))
    h = await login(api, "citizen")
    for i in range(5):
        await api.get(f"/api/cases/01FAKE{i:020d}", headers=hdr(h))
    async with services.repo.sessions() as s:
        flags = (await s.execute(select(Flag).where(Flag.kind == "id_probing"))).scalars().all()
    assert len(flags) == 1 and flags[0].user_id == h["_user"]["id"]
    events = await services.repo.subject_events("security", h["_user"]["id"])
    assert sum(e.kind == "access_denied" for e in events) == 5


# ---------------------------------------------------------------- step-up
async def test_step_up_gates_sensitive_actions(api):
    h = await login(api, "citizen")
    cid = h["_user"]["self_client_id"]
    r = await api.post("/api/portal-links/start", headers=hdr(h), json={"client_id": cid})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"
    r = await api.post("/api/me/step-up", headers=hdr(h), json={"otp_token": "000000"})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_failed"
    r = await api.post("/api/me/step-up", headers=hdr(h), json={"otp_token": "123456"})
    assert r.status_code == 200 and r.json()["step_up_until"]
    r = await api.post("/api/portal-links/start", headers=hdr(h), json={"client_id": cid,
                                                                       "redirect_uri": "vakriti://portal-linked"})
    assert r.status_code == 200
    url = r.json()["authorize_url"]
    assert "code_challenge_method=S256" in url and "client_id=vakriti-assistant" in url
    r = await api.post("/api/portal-links/start", headers=hdr(h), json={"client_id": cid,
                                                                       "redirect_uri": "https://evil.example/cb"})
    assert r.status_code == 422


async def test_document_download_needs_step_up_for_citizens(api):
    from tests.test_assistant_flow import png

    h = await login(api, "citizen")
    case_id = await _citizen_case(api, h)
    doc = (await api.post(f"/api/cases/{case_id}/documents", headers=hdr(h), data={"doc_type": "aadhaar"},
                          files={"file": ("a.png", png(), "image/png")})).json()
    r = await api.get(f"/api/documents/{doc['id']}/download", headers=hdr(h))
    assert r.status_code == 403 and r.json()["detail"]["code"] == "step_up_required"
    await api.post("/api/me/step-up", headers=hdr(h), json={"otp_token": "123456"})
    r = await api.get(f"/api/documents/{doc['id']}/download", headers=hdr(h))
    assert r.status_code == 200 and r.content.startswith(b"%PDF")
    other = await login(api, "citizen", phone="+919000000002")
    assert (await api.get(f"/api/documents/{doc['id']}/download", headers=hdr(other))).status_code == 403


async def test_new_device_pauses_portal_links(api, services):
    h = await login(api, "citizen")
    cid = h["_user"]["self_client_id"]
    async with services.repo.sessions() as s:
        s.add(PortalLink(client_id=cid, user_id=h["_user"]["id"], status="active"))
        await s.commit()
    first = (await api.post("/api/me/devices", headers=hdr(h), json={"push_token": "tok-A"})).json()
    assert first["new_device"] is False  # the first device is not "new"
    second = (await api.post("/api/me/devices", headers=hdr(h), json={"push_token": "tok-B"})).json()
    assert second["new_device"] is True and second["portal_links_paused"] == 1
    links = (await api.get(f"/api/portal-links?client_id={cid}", headers=hdr(h))).json()
    assert links[0]["paused_until"]
    notes = (await api.get("/api/notifications", headers=hdr(h))).json()
    assert notes[0]["kind"] == "new_device_login"


# ---------------------------------------------------------------- tasks
async def test_tasks_need_task_auth(api):
    assert (await api.post("/tasks/retention")).status_code == 401
    r = await api.post("/tasks/retention", headers={"X-Dev-Task": "wrong"})
    assert r.status_code == 401
    r = await api.post("/tasks/retention", headers={"X-Dev-Task": "vakriti-local-task-token"})
    assert r.status_code == 200 and r.json() == {"documents_deleted": 0, "wa_imports_purged": 0}
    h = await login(api, "platform_admin")  # a user token is not a task token
    assert (await api.post("/tasks/jobs", headers=hdr(h))).status_code == 401
