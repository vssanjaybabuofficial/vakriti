"""Scenario 4: officer and admin work.

A) Abuse: a citizen opens cases far faster than normal -> velocity_account flag (on the new case and again from
   POST /tasks/abuse-scan with the local task header) -> the flag's conversation is read with a stated reason
   (audited) -> resolved with "block" -> the citizen gets 403 account_blocked everywhere (also dev login) ->
   unblocked -> back to normal.
B) Policy: officer.north uploads a generated circular PDF with a rule line -> rules diff -> golden cases -> publish
   -> a new DHAS case pins the new version while an older case keeps v1; a too-strict circular fails its golden
   cases and cannot be published; only the platform admin rolls back (unknown version 404)."""
from __future__ import annotations

import secrets

from e2e_support import ApiSession, pdf, unique_phone, wait_for


def test_velocity_flag_block_and_unblock(servers):
    citizen = ApiSession.login(servers.api, "citizen", phone=unique_phone(), name="Velocity Tester")
    admin = ApiSession.login(servers.api, "platform_admin")
    officer = ApiSession.login(servers.api, "district_officer")
    me = citizen.ok("GET", "/api/me")
    citizen.consent(me["self_client_id"], "assist")
    conv = citizen.ok("POST", "/api/conversations", json={})
    citizen.say(conv["id"], "I want an income certificate")

    # ---- more new cases in a day than VAKRITI_ABUSE_CASES_PER_ACCOUNT_DAY (5)
    for _ in range(6):
        citizen.ok("POST", "/api/cases", json={"scheme": "DIC"})

    def velocity_flag():
        flags = admin.ok("GET", "/api/officer/flags", params={"status": "open", "kind": "velocity_account"})
        return next((f for f in flags if f["user_id"] == citizen.id), None)

    flag = wait_for(velocity_flag, timeout=20, what="velocity_account flag")
    assert flag["score"] > 0 and flag["reasons"] and flag["user_name"] == "Velocity Tester"

    # ---- the hourly scan (task auth: the local shared header; nothing without it)
    r = citizen.post("/tasks/abuse-scan")
    assert r.status_code == 401, r.text
    scan = ApiSession(servers.api, None, None, headers={"X-Dev-Task": servers.task_token}).ok("POST",
                                                                                               "/tasks/abuse-scan")
    assert scan["users_scanned"] >= 1 and isinstance(scan["flags"], list), scan
    flags = admin.ok("GET", "/api/officer/flags", params={"status": "open", "kind": "velocity_account"})
    assert len([f for f in flags if f["user_id"] == citizen.id]) == 1  # updated, not duplicated

    # ---- reading the conversation needs a reason, and is audited
    r = admin.get(f"/api/officer/flags/{flag['id']}/conversation", params={"reason": "why"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "reason_required"
    convo = admin.ok("GET", f"/api/officer/flags/{flag['id']}/conversation",
                     params={"reason": "Reviewing a velocity flag"})
    assert convo["flag_id"] == flag["id"]
    # a district officer may not touch a flag outside their district
    r = officer.post(f"/api/officer/flags/{flag['id']}/resolve", json={"action": "dismiss", "note": ""})
    assert r.status_code == 403, r.text

    # ---- resolve with "block" (a note is required)
    r = admin.post(f"/api/officer/flags/{flag['id']}/resolve", json={"action": "block", "note": ""})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "note_required"
    resolved = admin.ok("POST", f"/api/officer/flags/{flag['id']}/resolve",
                        json={"action": "block", "note": "Six cases in a few seconds from one account"})
    assert resolved["status"] == "resolved" and resolved["resolution"]["blocked_user"] == citizen.id
    r = admin.post(f"/api/officer/flags/{flag['id']}/resolve", json={"action": "dismiss", "note": ""})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "flag_not_open"

    # ---- the blocked citizen is refused everywhere
    for method, path, kw in (("GET", "/api/me", {}), ("GET", "/api/cases", {}),
                             ("POST", "/api/cases", {"json": {"scheme": "DIC"}})):
        r = citizen.http.request(method, path, **kw)
        assert r.status_code == 403 and r.json()["detail"]["code"] == "account_blocked", (path, r.text)
    r = citizen.http.post("/api/dev/login", json={"role": "citizen", "phone": citizen.user["phone"]})
    assert r.status_code == 403 and r.json()["detail"]["code"] == "account_blocked", r.text
    users = admin.ok("GET", "/api/officer/users", params={"status": "blocked"})
    row = next(u for u in users if u["id"] == citizen.id)
    assert row["status"] == "blocked" and row["blocked_reason"] and "XXXXXX" in (row["phone"] or "")

    # ---- officers cannot block admins; nobody blocks themselves; double block is a conflict
    r = officer.post(f"/api/officer/users/{admin.id}/block", json={"reason": "testing scope"})
    assert r.status_code in (403, 404), r.text
    r = admin.post(f"/api/officer/users/{admin.id}/block", json={"reason": "testing self"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "cannot_block_self"
    r = admin.post(f"/api/officer/users/{citizen.id}/block", json={"reason": "again"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "already_blocked"

    # ---- unblock (reason required) -> the same token works again
    r = admin.post(f"/api/officer/users/{citizen.id}/unblock", json={"reason": ""})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "reason_required"
    back = admin.ok("POST", f"/api/officer/users/{citizen.id}/unblock",
                    json={"reason": "Spoke to the citizen: testing the app with a relative"})
    assert back["status"] == "active" and back["blocked_reason"] is None
    assert citizen.ok("GET", "/api/me")["status"] == "active"
    r = admin.post(f"/api/officer/users/{citizen.id}/unblock", json={"reason": "again please"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "not_blocked"

    # ---- every step is on the audit trail (the flag's and the user's chains verify)
    audit = admin.ok("GET", "/api/officer/audit", params={"limit": 200})
    assert audit["chain_valid"] is True
    kinds = {e["kind"] for e in audit["events"]}
    assert {"account_blocked", "conversation_accessed", "flag_resolved"} <= kinds, kinds
    for s in (citizen, admin, officer):
        s.close()


RAISE_LIMIT = ["Demo State circular 12/2026: Demo Health Assurance Scheme",
               "Families earning up to Rs 1,50,000 a year can now claim.",
               "R-303: annual_family_income lte 150000"]
TOO_STRICT = ["Demo State circular 13/2026 (draft, wrong)", "R-303: annual_family_income lte 50000"]


def _upload(officer: ApiSession, lines: list[str], title: str) -> dict:
    started = officer.ok("POST", "/api/officer/policies", data={"title": title, "scheme_code": "DHAS"},
                         files={"file": ("circular.pdf", pdf([*lines, f"ref {secrets.token_hex(4)}"]),
                                         "application/pdf")})
    assert started["status"] == "processing"
    return wait_for(lambda: (p := officer.ok("GET", f"/api/officer/policies/{started['id']}"))["status"]
                    != "processing" and p, timeout=60, what="policy extraction")


def test_policy_publish_pin_and_rollback(servers):
    officer = ApiSession.login(servers.api, "district_officer")
    admin = ApiSession.login(servers.api, "platform_admin")
    citizen = ApiSession.login(servers.api, "citizen", phone=unique_phone(), name="Policy Pin")
    schemes = {s["code"]: s for s in officer.ok("GET", "/api/officer/schemes")}
    v1 = schemes["DHAS"]["active_version"]
    before = citizen.ok("POST", "/api/cases", json={"scheme": "DHAS"})
    assert before["scheme_version"] == v1

    # ---- not a PDF / no title -> 422
    r = officer.post("/api/officer/policies", data={"title": "x", "scheme_code": "DHAS"},
                     files={"file": ("c.pdf", b"hello", "application/pdf")})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "not_a_pdf", r.text

    published = None
    try:
        # ---- too strict: golden cases fail -> publish refused
        bad = _upload(officer, TOO_STRICT, "Circular 13/2026")
        assert bad["status"] == "ready", bad
        assert bad["golden"]["failed"] >= 1, bad["golden"]
        r = officer.post(f"/api/officer/policies/{bad['id']}/publish")
        assert r.status_code == 409 and r.json()["detail"]["code"] == "golden_failed", r.text

        # ---- the real circular: diff -> golden -> publish
        pol = _upload(officer, RAISE_LIMIT, "Circular 12/2026")
        assert pol["status"] == "ready" and pol["scheme_code"] == "DHAS" and pol["district_id"] == "D-NORTH", pol
        diff = {d["rule_id"]: d for d in pol["rules_diff"]}
        assert diff["R-303"]["op"] == "change", pol["rules_diff"]
        assert "150000" in str(diff["R-303"]["after"]) and "120000" in str(diff["R-303"]["before"])
        assert pol["golden"]["failed"] == 0 and pol["golden"]["passed"] >= 3, pol["golden"]
        new_version = pol["proposed_version"]
        assert new_version and new_version != v1
        assert pol["id"] in [p["id"] for p in officer.ok("GET", "/api/officer/policies")]
        published = officer.ok("POST", f"/api/officer/policies/{pol['id']}/publish")
        assert published["status"] == "published" and published["published_at"]
        r = officer.post(f"/api/officer/policies/{pol['id']}/publish")
        assert r.status_code == 409, r.text

        schemes = {s["code"]: s for s in officer.ok("GET", "/api/officer/schemes")}
        assert schemes["DHAS"]["active_version"] == new_version
        statuses = {v["version"]: v["status"] for v in schemes["DHAS"]["versions"]}
        assert statuses[new_version] == "active" and statuses[v1] == "retired", statuses

        # ---- new cases pin the new version; the case in progress keeps v1
        after = citizen.ok("POST", "/api/cases", json={"scheme": "DHAS"})
        assert after["scheme_version"] == new_version
        assert citizen.case(before["id"])["scheme_version"] == v1
        listed = {s["code"]: s for s in citizen.ok("GET", "/api/schemes")}
        assert listed["DHAS"]["version"] == new_version

        # ---- rollback is admin-only
        r = officer.post("/api/admin/schemes/DHAS/rollback", json={"version": v1})
        assert r.status_code == 403 and r.json()["detail"]["code"] == "forbidden", r.text
        r = admin.post("/api/admin/schemes/DHAS/rollback", json={"version": "dhas_v99"})
        assert r.status_code == 404, r.text
    finally:
        if published is not None:
            rolled = admin.ok("POST", "/api/admin/schemes/DHAS/rollback", json={"version": v1})
            assert rolled["active_version"] == v1
    rolled_case = citizen.ok("POST", "/api/cases", json={"scheme": "DHAS"})
    assert rolled_case["scheme_version"] == v1
    audit = admin.ok("GET", "/api/officer/audit", params={"limit": 300})
    assert audit["chain_valid"] is True
    for s in (officer, admin, citizen):
        s.close()


def test_officer_dashboard_staff_accounts_and_kill_switch(servers):
    """C) The officer dashboard numbers, staff accounts (officers create operators in their district, the admin
    creates officers) and the admin's runtime kill switch."""
    import re

    officer = ApiSession.login(servers.api, "district_officer")
    admin = ApiSession.login(servers.api, "platform_admin")
    north = officer.ok("GET", "/api/officer/overview")
    assert north["district_id"] == "D-NORTH" and isinstance(north["by_status"], dict)
    everything = admin.ok("GET", "/api/officer/overview")
    assert everything["district_id"] is None and everything["cases_total"] >= north["cases_total"]
    by_scheme = officer.ok("GET", "/api/officer/analytics", params={"group_by": "scheme"})
    assert all(set(row) == {"key", "count"} for row in by_scheme)
    weeks = officer.ok("GET", "/api/officer/analytics", params={"group_by": "week", "from": "2026-01-01",
                                                                "to": "2026-12-31"})
    assert all(re.fullmatch(r"\d{4}-W\d{2}", row["key"]) for row in weeks), weeks
    r = officer.get("/api/officer/analytics", params={"group_by": "colour"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_group_by"
    assert {d["id"] for d in officer.ok("GET", "/api/districts")} == {"D-NORTH"}
    assert {c["district_id"] for c in officer.ok("GET", "/api/csc-centres")} == {"D-NORTH"}

    # ---- staff accounts
    email = f"op.{secrets.token_hex(3)}@demo.local"
    made = officer.ok("POST", "/api/officer/users", json={"role": "csc_operator", "email": email,
                                                          "name": "New Operator", "csc_id": "CSC-N-001"})
    assert made["role"] == "csc_operator" and made["district_id"] == "D-NORTH" and made["status"] == "active"
    r = officer.post("/api/officer/users", json={"role": "csc_operator", "email": email, "csc_id": "CSC-N-001"})
    assert r.status_code == 409 and r.json()["detail"]["code"] == "user_exists"
    r = officer.post("/api/officer/users", json={"role": "csc_operator", "email": "x" + email, "csc_id": "CSC-S-001"})
    assert r.status_code == 403, r.text
    r = officer.post("/api/officer/users", json={"role": "csc_operator", "email": "y" + email, "csc_id": "CSC-X"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_csc"
    r = officer.post("/api/officer/users", json={"role": "district_officer", "email": "z" + email,
                                                 "csc_id": "CSC-N-001"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_role"
    r = officer.post("/api/admin/officers", json={"email": "o" + email, "district_id": "D-SOUTH"})
    assert r.status_code == 403
    off = admin.ok("POST", "/api/admin/officers", json={"email": "o" + email, "name": "South Two",
                                                        "district_id": "D-SOUTH"})
    assert off["role"] == "district_officer" and off["district_id"] == "D-SOUTH"
    r = admin.post("/api/admin/officers", json={"email": "p" + email, "district_id": "D-WEST"})
    assert r.status_code == 422 and r.json()["detail"]["code"] == "bad_district"
    listed = officer.ok("GET", "/api/officer/users", params={"role": "csc_operator", "q": email})
    assert [u["id"] for u in listed] == [made["id"]]

    # ---- kill switch (admin only; pauses live voice, chat keeps working)
    assert officer.get("/api/admin/kill-switch").status_code == 403
    try:
        on = admin.ok("POST", "/api/admin/kill-switch", json={"on": True, "reason": "e2e drill"})
        assert on["runtime_kill_switch"] is True and on["reason"] == "e2e drill"
        assert officer.ok("GET", "/api/officer/overview")["live_paused"] is True
    finally:
        off_state = admin.ok("POST", "/api/admin/kill-switch", json={"on": False})
    assert off_state["runtime_kill_switch"] is False
    assert officer.ok("GET", "/api/officer/overview")["live_paused"] is False
    for s in (officer, admin):
        s.close()
