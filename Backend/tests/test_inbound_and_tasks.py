"""Inbound WhatsApp from a known citizen -> their conversation (text / voice note / document, simulated replies),
Twilio TwiML signature checks, the budget kill switch, and live-voice transcripts stored as messages."""
import base64
import json
from datetime import timedelta

import pytest

from app.api import webhooks
from app.store.entities import Conversation, Document
from app.store.models import utcnow
from tests.conftest import AsgiWebSocket, hdr, login, reset_settings
from tests.fixtures.whatsapp import OPUS_BYTES, jpeg_bytes

TASK = {"X-Dev-Task": "vakriti-local-task-token"}
PHONE = "919000000001"  # Meta sends the number without "+"


def wa(kind: str, wamid: str, frm: str = PHONE, **body) -> bytes:
    msg = {"from": frm, "id": wamid, "type": kind, kind: body}
    return json.dumps({"entry": [{"changes": [{"value": {"messages": [msg]}}]}]}).encode()


@pytest.fixture
def sent(services, monkeypatch):
    out: list[tuple[str, str | None, str]] = []

    async def fake_send(topic, to, body):
        out.append((topic, to, body))
        return {"simulated": True}

    monkeypatch.setattr(services.whatsapp, "send_text", fake_send)
    return out


async def _messages(api, h, conv_id):
    return (await api.get(f"/api/conversations/{conv_id}/messages", headers=hdr(h))).json()


async def _consent(api, h, client_id):
    r = await api.post("/api/consents", headers=hdr(h), json={"client_id": client_id, "purpose": "assist",
                                                               "granted": True, "language": "en",
                                                               "text_version": "v1"})
    assert r.status_code == 200


async def test_inbound_text_goes_to_the_latest_conversation(api, services, sent):
    cit = await login(api, "citizen")
    client_id = cit["_user"]["self_client_id"]
    await _consent(api, cit, client_id)
    conv = (await api.post("/api/conversations", headers=hdr(cit), json={"client_id": client_id})).json()

    r = await api.post("/webhooks/whatsapp", content=wa("text", "wamid.A1", body="I need an income certificate"))
    assert r.status_code == 200 and r.json() == {"handled": 1}
    await webhooks.drain()
    msgs = await _messages(api, cit, conv["id"])
    assert msgs[0]["role"] == "user" and msgs[0]["text"] == "I need an income certificate"
    assert msgs[-1]["role"] == "assistant" and msgs[-1]["text"]
    assert sent and sent[-1][1] == PHONE and sent[-1][2] == msgs[-1]["text"]  # simulated WhatsApp reply

    # a webhook retry (same message id) is not stored twice; an unknown number is ignored
    r = await api.post("/webhooks/whatsapp", content=wa("text", "wamid.A1", body="I need an income certificate"))
    await webhooks.drain()
    assert r.json() == {"handled": 1}
    assert len([m for m in await _messages(api, cit, conv["id"]) if m["role"] == "user"]) == 1
    r = await api.post("/webhooks/whatsapp", content=wa("text", "wamid.X", frm="910000000000", body="hi"))
    assert r.json() == {"handled": 0}


async def test_inbound_outside_window_starts_a_new_conversation_and_needs_consent(api, services, sent):
    cit = await login(api, "citizen")
    client_id = cit["_user"]["self_client_id"]
    old = (await api.post("/api/conversations", headers=hdr(cit), json={"client_id": client_id})).json()
    async with services.repo.sessions() as s:
        row = await s.get(Conversation, old["id"])
        row.updated_at = utcnow() - timedelta(hours=30)
        await s.commit()
    await api.post("/webhooks/whatsapp", content=wa("text", "wamid.B1", body="hello"))
    convs = (await api.get("/api/conversations", params={"client_id": client_id}, headers=hdr(cit))).json()
    assert len(convs) == 2
    new_id = next(c["id"] for c in convs if c["id"] != old["id"])
    msgs = await _messages(api, cit, new_id)
    assert [m["role"] for m in msgs] == ["user", "assistant"] and "allow the assistant" in msgs[1]["text"]
    assert await _messages(api, cit, old["id"]) == []


async def test_inbound_voice_note_offline_and_document_to_case(api, services, sent):
    cit = await login(api, "citizen")
    await _consent(api, cit, cit["_user"]["self_client_id"])
    case = (await api.post("/api/cases", headers=hdr(cit), json={"scheme": "DIC"})).json()
    conv = (await api.post("/api/conversations", headers=hdr(cit), json={"case_id": case["id"]})).json()
    services.whatsapp.simulated_media.update({"media-voice": (OPUS_BYTES, "audio/ogg; codecs=opus"),
                                              "media-img": (jpeg_bytes(), "image/jpeg")})

    await api.post("/webhooks/whatsapp", content=wa("audio", "wamid.V1", id="media-voice", voice=True))
    msgs = await _messages(api, cit, conv["id"])
    assert msgs[0]["modality"] == "voice_note" and "transcription unavailable offline" in msgs[0]["text"]
    assert msgs[1]["role"] == "assistant" and "type your message" in msgs[1]["text"]

    await api.post("/webhooks/whatsapp", content=wa("image", "wamid.I1", id="media-img", caption="ration card"))
    msgs = await _messages(api, cit, conv["id"])
    assert msgs[-2]["text"] == "[image] ration card" and "added it to your application" in msgs[-1]["text"]
    async with services.repo.sessions() as s:
        from sqlalchemy import select

        docs = (await s.execute(select(Document).where(Document.case_id == case["id"]))).scalars().all()
    assert len(docs) == 1 and docs[0].source == "whatsapp"

    await api.post("/webhooks/whatsapp", content=wa("image", "wamid.I2", id="media-missing"))
    assert "could not open" in (await _messages(api, cit, conv["id"]))[-1]["text"]


async def test_inbound_from_blocked_citizen_is_ignored(api, services, sent):
    cit = await login(api, "citizen")
    await services.users.block(cit["_user"]["id"], "test", None)
    r = await api.post("/webhooks/whatsapp", content=wa("text", "wamid.Z", body="hello"))
    assert r.json() == {"handled": 0}


async def test_twilio_voice_webhook_signature(api, services, monkeypatch):
    r = await api.post("/webhooks/twilio/voice", data={"CallSid": "CA1", "From": "+919000000001"})
    assert r.status_code == 200 and "<Stream" in r.text and "/ws/ivr?key=" in r.text  # local, no token
    monkeypatch.setenv("VAKRITI_TWILIO_AUTH_TOKEN", "twilio-test-token")
    from app.security.secrets import secrets

    secrets.cache_clear()
    try:
        form = {"CallSid": "CA2", "From": "+919000000001"}
        r = await api.post("/webhooks/twilio/voice", data=form)
        assert r.status_code == 401 and r.json()["detail"]["code"] == "bad_signature"
        sig = webhooks.twilio_signature("twilio-test-token", "http://test/webhooks/twilio/voice", form)
        r = await api.post("/webhooks/twilio/voice", data=form, headers={"X-Twilio-Signature": sig})
        assert r.status_code == 200 and r.headers["content-type"].startswith("application/xml")
        bad = webhooks.twilio_signature("twilio-test-token", "http://test/webhooks/twilio/voice", {**form, "x": "1"})
        r = await api.post("/webhooks/twilio/voice", data=form, headers={"X-Twilio-Signature": bad})
        assert r.status_code == 401
        events = await services.repo.subject_events("security", "twilio-webhook")
        assert [e.kind for e in events] == ["webhook_signature_rejected"] * 2
    finally:
        monkeypatch.delenv("VAKRITI_TWILIO_AUTH_TOKEN")
        reset_settings()


def _budget(cost: float, budget: float, exceeded: float) -> dict:
    data = {"budgetDisplayName": "vakriti", "costAmount": cost, "budgetAmount": budget,
            "alertThresholdExceeded": exceeded, "currencyCode": "USD"}
    return {"message": {"data": base64.b64encode(json.dumps(data).encode()).decode()}, "subscription": "s"}


async def test_budget_alert_trips_kill_switch_and_pauses_live_voice(api, services):
    from app.main import app
    from app.runtime import state

    admin = await login(api, "platform_admin")
    off = await login(api, "district_officer")
    cit = await login(api, "citizen")
    case = (await api.post("/api/cases", headers=hdr(cit), json={"scheme": "DIC"})).json()
    try:
        assert (await api.post("/tasks/budget-alert", json=_budget(300, 250, 1.0))).status_code == 401
        r = await api.post("/tasks/budget-alert", headers=TASK, json=_budget(130, 250, 0.5))
        assert r.status_code == 200 and r.json()["kill_switch"] is False and not state.kill_switch
        r = await api.post("/tasks/budget-alert", headers=TASK, json=_budget(251, 250, 1.0))
        assert r.json()["kill_switch"] is True and r.json()["tripped"] is True
        assert (await api.get("/api/officer/overview", headers=hdr(off))).json()["live_paused"] is True

        ws = AsgiWebSocket(app, f"/ws/voice/{case['id']}")
        await ws.connect()
        await ws.send_json({"type": "auth", "token": cit["Authorization"].split()[1]})
        assert (await ws.receive())["type"] == "auth_ok"
        err = await ws.receive()
        assert err["type"] == "error" and err["code"] == "live_paused"
        assert await ws.receive() == {"close": 4503}
        await ws.disconnect()
        r = await api.post("/webhooks/twilio/voice", data={"CallSid": "CA3"})
        assert "<Hangup/>" in r.text

        assert (await api.post("/api/admin/kill-switch", headers=hdr(off), json={"on": False})).status_code == 403
        r = await api.post("/api/admin/kill-switch", headers=hdr(admin), json={"on": False, "reason": "budget raised"})
        assert r.status_code == 200 and r.json()["kill_switch"] is False
        kinds = [e.kind for e in await services.repo.subject_events("security", "kill-switch")]
        assert kinds == ["kill_switch_on", "kill_switch_off"]
    finally:
        state.set_kill_switch(False)
        state.last_budget_alert = {}


async def test_live_transcript_lines_are_stored_as_messages(api, services):
    op = await login(api, "csc_operator")
    client = (await api.post("/api/clients", headers=hdr(op), json={"name": "Voice Caller", "language": "en",
                                                                     "district_id": "D-NORTH"})).json()
    case = (await api.post("/api/cases", headers=hdr(op), json={"client_id": client["id"], "scheme": "DEP"})).json()
    # the prototype text-replay route cannot write lines into a 2.0 conversation (it could speak as Vakriti)
    r = await api.post(f"/api/cases/{case['id']}/transcript", headers=hdr(op), json={"speaker": "vakriti",
                                                                                  "text": "x"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "use_assistant"
    # the live-voice session (WS /ws/voice) stores each transcript line as a message
    from app.auth.users import AuthUser
    from app.main import LiveCaseSession, _noop_bytes, _noop_json

    sess = LiveCaseSession(services.supervisor, case["id"], _noop_bytes, _noop_json, router=services.router,
                           user=AuthUser(**{k: v for k, v in op["_user"].items()
                                            if k in AuthUser.__dataclass_fields__}))
    for speaker, text in (("citizen", "I want the pension"), ("vakriti", "Sure, what is your age?")):
        await sess.record_line(speaker, text)
    convs = (await api.get("/api/conversations", params={"client_id": client["id"]}, headers=hdr(op))).json()
    assert len(convs) == 1 and convs[0]["case_id"] == case["id"]
    msgs = await _messages(api, op, convs[0]["id"])
    assert [(m["role"], m["modality"], m["text"]) for m in msgs] == [
        ("user", "live", "I want the pension"), ("assistant", "live", "Sure, what is your age?")]
