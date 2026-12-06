"""M6 end to end with VAKRITI_FAKE_LLM: eligible DHAS -> documents -> approval card -> confirm -> draft job queued."""
import io

from PIL import Image
from sqlalchemy import select

from app.store.entities import Job, PortalLink
from tests.conftest import hdr, login, parse_sse


def png(color=(200, 180, 160), size=(600, 400)) -> bytes:
    buf = io.BytesIO()
    Image.new("RGB", size, color).save(buf, "PNG")
    return buf.getvalue()


async def link_portal(core, client_id: str, user_id: str) -> None:
    """Stand-in for a completed OAuth link (the OAuth flow itself is covered in test_portal_client)."""
    async with core.repo.sessions() as s:
        s.add(PortalLink(client_id=client_id, user_id=user_id, status="active",
                         refresh_token_enc=core.portal_links.cipher.encrypt("rt-1"), scopes="draft:write status:read"))
        await s.commit()


async def say(api, h, conv_id, text, key=None):
    res = await api.post(f"/api/conversations/{conv_id}/messages", headers=hdr(h),
                         json={"text": text, "idempotency_key": key})
    assert res.status_code == 200, res.text
    assert res.headers["content-type"].startswith("text/event-stream")
    return parse_sse(res.text)


def reply(events) -> str:
    done = [d for e, d in events if e == "done"]
    assert done, events
    return done[-1]["message"]["text"]


def cards(events, kind=None):
    return [d for e, d in events if e == "card" and (kind is None or d["type"] == kind)]


async def test_sse_flow_dhas_to_draft_job(api, services):
    h = await login(api, "citizen")
    me = (await api.get("/api/me", headers=hdr(h))).json()
    client_id = me["self_client_id"]
    conv = (await api.post("/api/conversations", headers=hdr(h), json={})).json()

    # assist consent is required before the assistant answers
    ev = await say(api, h, conv["id"], "hello")
    assert ev[0] == ("error", {"code": "consent_required", "message": ev[0][1]["message"]})
    for purpose in ("assist", "portal_draft"):
        r = await api.post("/api/consents", headers=hdr(h), json={"client_id": client_id, "purpose": purpose,
                                                                   "granted": True, "language": "en"})
        assert r.status_code == 200, r.text
    await link_portal(services, client_id, me["id"])

    ev = await say(api, h, conv["id"], "I need help with a hospital claim for heart surgery", key="k1")
    assert ev[0][0] == "user_message"
    assert any(e == "tool" and d["name"] == "start_application" for e, d in ev)
    # idempotent replay: same key -> same reply, no new turn
    again = await say(api, h, conv["id"], "I need help with a hospital claim for heart surgery", key="k1")
    assert [e for e, _ in again] == ["user_message", "done"]
    assert again[-1][1]["message"]["id"] == ev[-1][1]["message"]["id"]

    answers = ["Murugesan", "ration card ABCD123456", "income is 90000", "Lakeside Heart Centre",
               "Cardiac CABG", "120000", "North District"]
    seen_eligible = False
    for text in answers:
        ev = await say(api, h, conv["id"], text)
        seen_eligible |= any(c["data"]["outcome"] == "eligible" for c in cards(ev, "eligibility"))
        if cards(ev, "documents_needed"):
            break
    assert seen_eligible, reply(ev)
    needed = cards(ev, "documents_needed")
    assert needed, reply(ev)

    convs = (await api.get(f"/api/conversations/{conv['id']}", headers=hdr(h))).json()
    case_id = convs["case_id"]
    case = (await api.get(f"/api/cases/{case_id}", headers=hdr(h))).json()
    assert case["scheme"] == "DHAS" and case["decision"]["outcome"] == "eligible"
    assert case["facts"]["mobile"] == "9000000001"

    for doc in ("ration_card", "aadhaar", "hospital_estimate", "income_certificate"):
        r = await api.post(f"/api/cases/{case_id}/documents", headers=hdr(h), data={"doc_type": doc},
                           files={"file": (f"{doc}.png", png(), "image/png")})
        assert r.status_code == 200, r.text
        assert r.json()["status"] == "verified" and r.json()["bytes"] <= 200 * 1024

    ev = await say(api, h, conv["id"], "done, uploaded all")
    approval = cards(ev, "approval")
    assert approval, reply(ev)
    data = approval[0]["data"]
    assert data["proposal_id"] and data["scheme"] == "DHAS"
    assert {f["key"] for f in data["fields"]} >= {"beneficiary_name", "claim_amount"}
    assert data["left_for_citizen"]

    ev = await say(api, h, conv["id"], "yes")
    assert any(e == "tool" and d["name"] == "confirm_proposal" and d["status"] == "done" for e, d in ev)
    # skip the undo window: the Guardian commits -> the portal_draft job is queued (worker in manual mode)
    r = await api.post(f"/api/proposals/{data['proposal_id']}/commit", headers=hdr(h))
    assert r.status_code == 200, r.text
    assert r.json()["state"] == "committed"
    async with services.repo.sessions() as s:
        jobs = (await s.execute(select(Job).where(Job.kind == "portal_draft"))).scalars().all()
    assert len(jobs) == 1 and jobs[0].status == "queued" and jobs[0].payload["case_id"] == case_id
    case = (await api.get(f"/api/cases/{case_id}", headers=hdr(h))).json()
    assert case["status"] == "draft_saving"

    msgs = (await api.get(f"/api/conversations/{conv['id']}/messages", headers=hdr(h))).json()
    assert [m["seq"] for m in msgs] == sorted(m["seq"] for m in msgs)
    assert any(c["type"] == "approval" for m in msgs for c in m["cards"])
