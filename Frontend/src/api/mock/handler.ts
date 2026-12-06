// In-browser mock of the backend API (VITE_MOCK_API=true). Intercepts fetch for /api/*; state lives in memory.
import type { CaseCard, ChatMessage, Client, ImportJob, Me, Overview, Policy, Role, StaffUser } from "../types";
import * as F from "./fixtures";
import * as W from "./worstCase";

const DS = W.currentDataset();
const pickData = <T,>(demo: T, worst: T, empty: T): T => structuredClone(DS === "worst" ? worst : DS === "empty" ? empty : demo);

const db = {
  clients: pickData(F.CLIENTS, W.WORST_CLIENTS, []),
  cases: pickData(F.CASES, W.WORST_CASES, []),
  consents: structuredClone(F.CONSENTS),
  links: structuredClone(F.PORTAL_LINKS),
  hitl: pickData(F.HITL, W.WORST_HITL, []),
  notifications: pickData(F.NOTIFICATIONS, W.WORST_NOTIFICATIONS, []),
  messages: structuredClone(F.MESSAGES) as Record<string, ChatMessage[]>,
  conversations: [] as { id: string; client_id: string | null; case_id: string | null }[],
  staff: pickData(F.STAFF, W.WORST_STAFF, []),
  flags: pickData(F.FLAGS, W.WORST_FLAGS, []),
  policies: pickData(F.POLICIES, F.POLICIES, []),
  schemes: structuredClone(F.SCHEME_VERSIONS),
  audit: structuredClone(F.AUDIT),
  imports: new Map<string, { job: ImportJob; polls: number }>(),
  policyPolls: new Map<string, number>(),
  killSwitch: { kill_switch: false, runtime_kill_switch: false, reason: null as string | null, since: null as string | null, last_budget_alert: null },
  steppedUp: false,
  proposals: new Map<string, string>(),
};

const delay = (ms: number) => new Promise((r) => setTimeout(r, ms));
const id = (p: string) => `${p}${Math.random().toString(36).slice(2, 10).toUpperCase()}`;
const json = (body: unknown, status = 200) => new Response(JSON.stringify(body), { status, headers: { "Content-Type": "application/json" } });
const err = (status: number, code: string, message: string) => json({ detail: { code, message } }, status);

const ACCOUNTS: Record<string, Partial<Me>> = {
  csc_operator: { name: "Priya Natarajan", email: "op1@demo.local", csc_id: "CSC-N-001", district_id: "D-NORTH" },
  district_officer: { name: "R. Anand", email: "officer.north@demo.local", district_id: "D-NORTH" },
  platform_admin: { name: "Platform Admin", email: "admin@demo.local" },
};

function meFromToken(auth: string | null): Me | null {
  const m = auth?.match(/^Bearer mock\.([a-z_]+)$/);
  if (!m) return null;
  const role = m[1] as Role;
  const a = ACCOUNTS[role] ?? {};
  return {
    id: `u-${role}`, role, name: a.name ?? role, phone: null, email: a.email ?? null, language: null,
    district_id: a.district_id ?? null, csc_id: a.csc_id ?? null, status: "active", self_client_id: null,
  };
}

function caseFor(caseId: string) {
  return db.cases.find((c) => c.id === caseId);
}

function sse(events: [string, unknown, number][]): Response {
  const enc = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    async start(ctrl) {
      for (const [name, data, wait] of events) {
        await delay(wait);
        // Split one event across two chunks sometimes, to exercise the incremental parser.
        const text = `event: ${name}\ndata: ${JSON.stringify(data)}\n\n`;
        const cut = Math.floor(text.length / 2);
        ctrl.enqueue(enc.encode(text.slice(0, cut)));
        ctrl.enqueue(enc.encode(text.slice(cut)));
      }
      ctrl.close();
    },
  });
  return new Response(stream, { status: 200, headers: { "Content-Type": "text/event-stream" } });
}

function words(text: string): string[] {
  return text.match(/\S+\s*/g) ?? [text];
}

function assistantReply(convId: string, text: string): Response {
  const conv = db.conversations.find((c) => c.id === convId);
  const kase = conv?.case_id ? caseFor(conv.case_id) : undefined;
  const list = (db.messages[conv?.case_id ?? convId] ??= []);
  const seq = (list.at(-1)?.seq ?? 0) + 1;
  const user: ChatMessage = { seq, role: "user", modality: "text", text, cards: [], created_at: new Date().toISOString() };
  list.push(user);
  const lower = text.toLowerCase();
  const scheme = kase?.scheme ?? "DHAS";
  let reply: string;
  let tool: string;
  let cards: { type: string; data: Record<string, unknown> }[];
  if (kase?.status === "on_hold_review") {
    tool = "check_case";
    reply = "This case needs a manual check before I can save a draft. Please check the original documents, then clear the hold.";
    cards = [{ type: "hold", data: { reason: kase.hold_reason ?? "Risk checks need a person to look at this case." } }];
  } else if (/draft|save|approve|ready|சேமி|ड्राफ्ट/.test(lower)) {
    tool = "propose_draft";
    reply = "Here is exactly what I will fill in the portal draft. Please read it to the citizen and approve.";
    const pid = id("PR");
    db.proposals.set(pid, kase?.id ?? "");
    cards = [{
      type: "approval",
      data: {
        proposal_id: pid, scheme,
        fields: Object.entries(kase?.facts ?? { beneficiary_name: "Murugesan K", claim_amount: 90000 }).map(([key, value]) => ({ key, label: key, value })),
        left_for_citizen: ["Check every field on the portal", "Pay the fee, if any", "Submit with the OTP sent to the citizen's phone"],
        readback: Object.values(kase?.facts ?? {}).map(String).join(", ") || "Murugesan K, claim ₹90,000.",
      },
    }];
  } else if (/link|portal|இணை|लिंक/.test(lower)) {
    tool = "check_portal_link";
    reply = "The citizen's portal account is not linked yet. Link it once, and I can save drafts there.";
    cards = [{ type: "link_portal", data: {} }];
  } else if (/document|doc|ஆவண|दस्तावेज़/.test(lower)) {
    tool = "list_documents";
    reply = "These documents are still needed.";
    cards = [{ type: "documents_needed", data: { documents: [{ type: "income_proof", label: "Income proof" }, { type: "address_proof", label: "Address proof" }] } }];
  } else {
    tool = "check_eligibility";
    reply = scheme === "DEP"
      ? "The applicant meets the age and income rules for the Demo Elderly Pension. One document is still needed."
      : "Based on the facts so far, the citizen looks eligible. I checked these rules.";
    cards = [
      { type: "eligibility", data: { scheme, outcome: "eligible", cited_rules: [`${scheme}-R1`, `${scheme}-R2`, `${scheme}-R3`], failed_rules: [], missing_documents: scheme === "DEP" ? ["bank_passbook"] : [] } },
    ];
  }
  const done: ChatMessage = { seq: seq + 1, role: "assistant", modality: "text", text: reply, cards, created_at: new Date().toISOString() };
  list.push(done);
  return sse([
    ["user_message", user, 80],
    ["tool", { name: tool, status: "running", summary: "Working" }, 250],
    ["tool", { name: tool, status: "done", summary: "Done" }, 700],
    ...words(reply).map((w) => ["delta", { text: w }, 45] as [string, unknown, number]),
    ...cards.map((c) => ["card", c, 120] as [string, unknown, number]),
    ["done", { message: done }, 60],
  ]);
}

function overview(): Overview {
  if (DS === "worst") return { ...W.WORST_OVERVIEW, flags_open: db.flags.filter((f) => f.status === "open").length };
  if (DS === "empty") return W.EMPTY_OVERVIEW;
  const by_status: Record<string, number> = { intake: 38, documents: 52, readback: 9, on_hold_review: 7, draft_saved: 31, submitted: 44, under_review: 26, query_raised: 6, approved: 18, completed: 112, rejected: 11 };
  return {
    cases_total: Object.values(by_status).reduce((a, b) => a + b, 0), by_status,
    by_scheme: { DHAS: 168, DEP: 121, DIC: 65 }, drafts_saved: 31, submitted: 44, completed: 112, on_hold: 7,
    active_users_7d: 286, flags_open: db.flags.filter((f) => f.status === "open").length, avg_days_to_submit: 1.8,
    district_id: "D-NORTH", live_paused: db.killSwitch.kill_switch,
  };
}

type Handler = (m: RegExpMatchArray, req: { url: URL; method: string; body: unknown; form: FormData | null; me: Me }) => Response | Promise<Response>;
const routes: [string, RegExp, Handler][] = [
  ["GET", /^\/api\/me$/, (_m, r) => json(r.me)],
  ["PATCH", /^\/api\/me$/, (_m, r) => json({ ...r.me, ...(r.body as object) })],
  ["POST", /^\/api\/me\/step-up$/, (_m, r) => {
    const otp = (r.body as { otp_token?: string }).otp_token;
    if (otp !== "123456") return err(422, "invalid_otp", "That code is not correct. In the demo the code is 123456.");
    db.steppedUp = true;
    return json({ step_up_until: new Date(Date.now() + 10 * 60_000).toISOString() });
  }],
  ["GET", /^\/api\/schemes$/, () => json(F.SCHEMES)],
  ["GET", /^\/api\/districts$/, (_m, r) => json(F.DISTRICTS.filter((d) => r.me.role === "platform_admin" || d.id === r.me.district_id))],
  ["GET", /^\/api\/csc-centres$/, (_m, r) => {
    const did = r.url.searchParams.get("district_id");
    return json(F.CSC_CENTRES.filter((c) => (!did || c.district_id === did)
      && (r.me.role === "platform_admin" || (r.me.role === "csc_operator" ? c.id === r.me.csc_id : c.district_id === r.me.district_id))));
  }],
  ["GET", /^\/api\/clients$/, (_m, r) => {
    const q = (r.url.searchParams.get("q") ?? "").toLowerCase();
    return json(db.clients.filter((c) => !q || (c.name ?? "").toLowerCase().includes(q) || (c.phone ?? "").includes(q)));
  }],
  ["POST", /^\/api\/clients$/, (_m, r) => {
    const b = r.body as Partial<Client>;
    if (!b.name?.trim()) return err(422, "invalid", "Name is required.");
    const c: Client = { id: id("01JCL"), name: b.name, phone: b.phone ?? null, language: b.language ?? "ta", district_id: b.district_id ?? "D-NORTH", csc_id: "CSC-N-001", created_at: new Date().toISOString(), case_count: 0 };
    db.clients.unshift(c);
    return json(c, 201);
  }],
  ["GET", /^\/api\/clients\/([^/]+)$/, (m) => {
    const c = db.clients.find((x) => x.id === m[1]);
    if (!c) return err(404, "not_found", "Client not found.");
    const cases = db.cases.filter((k) => k.client_id === c.id);
    return json({ ...c, cases, documents: cases.flatMap((k) => k.documents), consents: db.consents.filter((k) => k.client_id === c.id) });
  }],
  ["GET", /^\/api\/consents$/, (_m, r) => json(db.consents.filter((c) => c.client_id === r.url.searchParams.get("client_id")))],
  ["POST", /^\/api\/consents$/, (_m, r) => {
    const b = r.body as F_Consent;
    const c = { ...b, id: id("cn"), created_at: new Date().toISOString() };
    db.consents = db.consents.filter((x) => !(x.client_id === b.client_id && x.purpose === b.purpose));
    db.consents.push(c);
    return json(c, 201);
  }],
  ["GET", /^\/api\/cases$/, (_m, r) => {
    const cid = r.url.searchParams.get("client_id");
    const st = r.url.searchParams.get("status");
    return json(db.cases.filter((c) => (!cid || c.client_id === cid) && (!st || c.status === st)));
  }],
  ["POST", /^\/api\/cases$/, (_m, r) => {
    const b = r.body as { client_id: string; scheme?: string };
    const client = db.clients.find((c) => c.id === b.client_id);
    const k: CaseCard = { id: id("01JCS"), client_id: b.client_id, client_name: client?.name, scheme: b.scheme ?? null, status: "intake", facts: {}, decision: null, documents: [], risk: null, portal_draft: null, created_at: new Date().toISOString() };
    db.cases.unshift(k);
    return json(k, 201);
  }],
  ["GET", /^\/api\/cases\/([^/]+)$/, (m) => {
    const k = caseFor(m[1]);
    return k ? json(k) : err(404, "not_found", "Case not found.");
  }],
  ["GET", /^\/api\/cases\/([^/]+)\/timeline$/, (m) => json({ chain_valid: true, events: db.audit.filter((e) => e.case_id === m[1]) })],
  ["POST", /^\/api\/cases\/([^/]+)\/documents$/, async (m, r) => {
    const k = caseFor(m[1]);
    if (!k) return err(404, "not_found", "Case not found.");
    const file = r.form?.get("file") as File | null;
    const docType = (r.form?.get("doc_type") as string) || "aadhaar";
    await delay(700);
    const bad = file && file.size > 5_000_000;
    const d = { id: id("d"), doc_type: docType, status: bad ? "unreadable" : "verified", issues: bad ? ["File is too large to read"] : [], holder_name: bad ? null : (k.client_name ?? null), bytes: file?.size ?? 0 };
    k.documents = [...k.documents.filter((x) => x.doc_type !== docType), d];
    return json(d, 201);
  }],
  ["POST", /^\/api\/cases\/([^/]+)\/clear-hold$/, (m, r) => {
    const k = caseFor(m[1]);
    if (!k) return err(404, "not_found", "Case not found.");
    if (!(r.body as { note?: string }).note?.trim()) return err(422, "note_required", "Write what you checked.");
    k.status = "readback";
    k.hold_reason = null;
    return json(k);
  }],
  ["POST", /^\/api\/cases\/([^/]+)\/draft\/propose$/, (m) => {
    const k = caseFor(m[1]);
    if (k?.status === "on_hold_review") return err(409, "case_on_hold", "This case is on hold for a manual check.");
    const pid = id("PR");
    db.proposals.set(pid, m[1]);
    return json({ proposal_id: pid, readback: "Read-back ready.", fields: [], left_for_citizen: [] });
  }],
  ["POST", /^\/api\/proposals\/([^/]+)\/confirm$/, (m) => {
    const k = caseFor(db.proposals.get(m[1]) ?? "");
    if (k) k.status = "draft_saving";
    setTimeout(() => {
      if (k && k.status === "draft_saving") {
        k.status = "draft_saved";
        k.portal_draft = { draft_ref: "DRF-" + id("").slice(0, 8), state: "DS", arn: null, status: "draft", portal_url: "/my" };
      }
    }, 15_000);
    return json({ id: m[1], case_id: k?.id ?? "", action: "save_portal_draft", changes: {}, readback: "", state: "undo_window",
      audience: "operator", left_for_citizen: [], undo_seconds: 15, undo_until: new Date(Date.now() + 15_000).toISOString() });
  }],
  ["POST", /^\/api\/proposals\/([^/]+)\/undo$/, (m) => {
    const k = caseFor(db.proposals.get(m[1]) ?? "");
    if (k) k.status = "readback";
    return json({ state: "undone" });
  }],
  ["GET", /^\/api\/conversations$/, (_m, r) => json(db.conversations.filter((c) => c.client_id === r.url.searchParams.get("client_id")))],
  ["POST", /^\/api\/conversations$/, (_m, r) => {
    const b = r.body as { client_id?: string; case_id?: string };
    const c = { id: id("CV"), client_id: b.client_id ?? null, case_id: b.case_id ?? null };
    db.conversations.push(c);
    return json(c, 201);
  }],
  ["GET", /^\/api\/conversations\/([^/]+)\/messages$/, (m) => {
    const c = db.conversations.find((x) => x.id === m[1]);
    return json(db.messages[c?.case_id ?? m[1]] ?? []);
  }],
  ["POST", /^\/api\/conversations\/([^/]+)\/messages$/, (m, r) => assistantReply(m[1], String((r.body as { text?: string }).text ?? ""))],
  ["POST", /^\/api\/portal-links\/start$/, (_m, r) => {
    if (!db.steppedUp) return err(403, "step_up_required", "Confirm it is you before linking a portal account.");
    const b = r.body as { client_id: string; redirect_uri: string };
    sessionStorage.setItem("vakriti.mock.linkClient", b.client_id);
    return json({ authorize_url: `${window.location.origin}/portal-linked?code=mockcode&state=mockstate` });
  }],
  ["POST", /^\/api\/portal-links\/complete$/, () => {
    const client_id = sessionStorage.getItem("vakriti.mock.linkClient") ?? db.clients[0].id;
    const l = { id: id("pl"), client_id, portal_user_ref: "PU-" + id(""), status: "active", scope: "draft:write status:read", created_at: new Date().toISOString() };
    db.links = db.links.filter((x) => x.client_id !== client_id);
    db.links.push(l);
    return json(l, 201);
  }],
  ["GET", /^\/api\/portal-links$/, (_m, r) => json(db.links.filter((l) => l.client_id === r.url.searchParams.get("client_id")))],
  ["DELETE", /^\/api\/portal-links\/([^/]+)$/, (m) => {
    db.links = db.links.filter((l) => l.id !== m[1]);
    return new Response(null, { status: 204 });
  }],
  ["GET", /^\/api\/hitl$/, (_m, r) => {
    const cid = r.url.searchParams.get("case_id");
    return json(db.hitl.filter((h) => !cid || h.case_id === cid));
  }],
  ["POST", /^\/api\/hitl\/([^/]+)$/, (m) => {
    db.hitl = db.hitl.filter((h) => h.id !== m[1]);
    return json({ ok: true });
  }],
  ["GET", /^\/api\/notifications$/, () => json(db.notifications)],
  ["POST", /^\/api\/notifications\/([^/]+)\/read$/, (m) => {
    const n = db.notifications.find((x) => x.id === m[1]);
    if (n) n.read = true;
    return json({ ok: true });
  }],
  ["POST", /^\/api\/imports\/whatsapp$/, (_m, r) => {
    if (r.form?.get("consent_confirmed") !== "true") return err(422, "consent_required", "Confirm the client's consent first.");
    const jid = id("IM");
    db.imports.set(jid, {
      polls: 0,
      job: {
        id: jid, status: "processing", summary: null, needs: [], items: [], client_id: String(r.form?.get("client_id") ?? ""),
      },
    });
    return json({ id: jid, status: "processing" }, 202);
  }],
  ["GET", /^\/api\/imports\/([^/]+)$/, (m) => {
    const rec = db.imports.get(m[1]);
    if (!rec) return err(404, "not_found", "Import not found.");
    rec.polls++;
    if (rec.polls >= 3 && rec.job.status === "processing") {
      rec.job = {
        ...rec.job, status: "ready",
        summary: "The client wants a pension for her mother (age 66). She shared Aadhaar and a passbook photo. Income is about ₹48,000 a year.",
        needs: ["Old-age pension for mother", "Help to find age proof"],
        items: [
          { id: "i1", kind: "need", value: "Pension for mother, Kamala (66)", source: { ts: "2026-11-28T10:14:00", sender: "Client", text: "Amma ku pension apply pannanum, avangalukku 66 vayasu" }, confidence: 0.93, applied: false },
          { id: "i2", kind: "fact", field: "applicant_name", value: "Kamala", source: { ts: "2026-11-28T10:15:00", sender: "Client", text: "Amma per Kamala" }, confidence: 0.88, applied: false },
          { id: "i3", kind: "fact", field: "date_of_birth", value: "1960-02-11", source: { ts: "2026-11-28T10:17:00", sender: "Client", text: "Aadhaar la DOB 11/02/1960 nu irukku" }, confidence: 0.71, applied: false },
          { id: "i4", kind: "fact", field: "annual_family_income", value: 48000, source: { ts: "2026-11-29T18:02:00", sender: "Client", media: "PTT-20261129-WA0003.opus", text: "(voice note) Maasam naalu aayiram varum" }, confidence: 0.62, applied: false },
          { id: "i5", kind: "document", doc_type: "aadhaar", source: { ts: "2026-11-28T10:16:00", sender: "Client", media: "IMG-20261128-WA0001.jpg" }, confidence: 0.95, applied: false },
          { id: "i6", kind: "document", doc_type: "bank_passbook", source: { ts: "2026-11-29T18:05:00", sender: "Client", media: "IMG-20261129-WA0004.jpg" }, confidence: 0.84, applied: false },
          { id: "i7", kind: "note", value: "Client asked if the pension can start this month.", source: { ts: "2026-11-30T09:00:00", sender: "Client", text: "Indha maasame varuma?" }, confidence: 0.8, applied: false },
        ],
      };
    }
    return json(rec.job);
  }],
  ["POST", /^\/api\/imports\/([^/]+)\/apply$/, (m, r) => {
    const rec = db.imports.get(m[1]);
    const b = r.body as { item_ids: string[]; case_id?: string; scheme?: string };
    if (!rec) return err(404, "not_found", "Import not found.");
    let caseId = b.case_id;
    if (!caseId) {
      const client = db.clients.find((c) => c.id === rec.job.client_id);
      const facts: Record<string, unknown> = {};
      for (const it of rec.job.items) if (b.item_ids.includes(it.id) && it.kind === "fact" && it.field) facts[it.field] = it.value;
      const k: CaseCard = { id: id("01JCS"), client_id: rec.job.client_id ?? "", client_name: client?.name, scheme: b.scheme ?? "DEP", status: "intake", facts, decision: null, documents: [], risk: null, portal_draft: null, created_at: new Date().toISOString() };
      db.cases.unshift(k);
      caseId = k.id;
    }
    rec.job.items = rec.job.items.map((it) => ({ ...it, applied: b.item_ids.includes(it.id) }));
    return json({ case_id: caseId, applied: b.item_ids, rejected: {}, documents: [] });
  }],
  // Officer
  ["GET", /^\/api\/officer\/overview$/, () => json(overview())],
  ["GET", /^\/api\/officer\/analytics$/, (_m, r) => {
    const g = r.url.searchParams.get("group_by");
    const o = overview();
    if (DS === "empty") return json([]);
    if (DS === "worst" && g === "week") return json(Array.from({ length: 26 }, (_, i) => ({ key: `2026-W${String(i + 23).padStart(2, "0")}`, count: i === 25 ? 0 : Math.round(1000 + i * 4000 + (i % 5) * 9000) })));
    if (g === "status") return json(Object.entries(o.by_status).map(([key, count]) => ({ key, count })));
    if (g === "csc") return json([{ key: "CSC-N-001", count: 211 }, { key: "CSC-N-002", count: 97 }, { key: "CSC-N-003", count: 46 }]);
    if (g === "week") return json(["2026-W41", "2026-W42", "2026-W43", "2026-W44", "2026-W45", "2026-W46", "2026-W47", "2026-W48"].map((key, i) => ({ key, count: [22, 31, 28, 40, 37, 52, 61, 48][i] })));
    return json(Object.entries(o.by_scheme).map(([key, count]) => ({ key, count })));
  }],
  ["GET", /^\/api\/officer\/users$/, (_m, r) => {
    const role = r.url.searchParams.get("role");
    const q = (r.url.searchParams.get("q") ?? "").toLowerCase();
    return json(db.staff.filter((u) => (!role || u.role === role) && (!q || `${u.name} ${u.email} ${u.csc_id}`.toLowerCase().includes(q))));
  }],
  ["POST", /^\/api\/officer\/users$/, (_m, r) => {
    const b = r.body as Partial<StaffUser>;
    if (db.staff.some((u) => u.email === b.email)) return err(409, "user_exists", "An account with this email already exists.");
    if (!F.CSC_CENTRES.some((c) => c.id === b.csc_id)) return err(422, "bad_csc", "Unknown centre.");
    const u: StaffUser = { id: id("u-"), role: "csc_operator", name: b.name ?? "", email: b.email ?? "", csc_id: b.csc_id ?? null, district_id: "D-NORTH", status: "active", created_at: new Date().toISOString(), last_active_at: null };
    db.staff.unshift(u);
    return json(u, 201);
  }],
  ["POST", /^\/api\/officer\/users\/([^/]+)\/(block|unblock)$/, (m, r) => {
    const u = db.staff.find((x) => x.id === m[1]);
    if (!u) return err(404, "not_found", "User not found.");
    if (((r.body as { reason?: string }).reason ?? "").trim().length < 3) return err(422, "reason_required", "Give a reason.");
    if (m[2] === "block" && u.status === "blocked") return err(409, "already_blocked", "This account is already blocked.");
    if (m[2] === "unblock" && u.status !== "blocked") return err(409, "not_blocked", "This account is not blocked.");
    u.status = m[2] === "block" ? "blocked" : "active";
    u.blocked_reason = m[2] === "block" ? (r.body as { reason: string }).reason : null;
    return json(u);
  }],
  ["GET", /^\/api\/officer\/flags$/, (_m, r) => {
    const st = r.url.searchParams.get("status") ?? "open";
    return json(db.flags.filter((f) => st === "all" || f.status === st));
  }],
  ["POST", /^\/api\/officer\/flags\/([^/]+)\/resolve$/, (m, r) => {
    const f = db.flags.find((x) => x.id === m[1]);
    if (!f) return err(404, "not_found", "Flag not found.");
    if (f.status !== "open") return err(409, "flag_not_open", `This flag is already ${f.status}.`);
    const { action, note = "" } = r.body as { action: "dismiss" | "block" | "hold_cases"; note?: string };
    if (action !== "dismiss" && note.trim().length < 3) return err(422, "note_required", "Say why.");
    f.status = action === "dismiss" ? "dismissed" : "resolved";
    f.resolved_at = new Date().toISOString();
    f.resolution = { action, note };
    if (action === "hold_cases" && f.case_id) {
      const k = caseFor(f.case_id);
      if (k) k.status = "on_hold_review";
      f.resolution.held_cases = k ? [k.id] : [];
    }
    if (action === "block" && f.user_id) f.resolution.blocked_user = f.user_id;
    return json(f);
  }],
  ["GET", /^\/api\/officer\/flags\/([^/]+)\/conversation$/, (m, r) => {
    if ((r.url.searchParams.get("reason")?.trim().length ?? 0) < 5) return err(422, "reason_required", "A reason is required.");
    db.audit.unshift({ seq: db.audit.length + 1, ts: new Date().toISOString(), actor: r.me.email ?? r.me.id, actor_role: r.me.role, action: "conversation_accessed", subject_type: "flag", subject_id: m[1], payload: { reason: r.url.searchParams.get("reason") }, hash: "new…" });
    return json({ flag_id: m[1], conversation_id: "CV-MOCK", conversations: ["CV-MOCK"], messages: [
      { seq: 1, role: "user", modality: "text", text: "Please file pension for my aunt also, use same passbook, she lives with us.", cards: [], created_at: F.ago(100) },
      { seq: 2, role: "assistant", modality: "text", text: "Each person needs their own bank account for the pension. I can't use the same passbook for two people.", cards: [], created_at: F.ago(99) },
      { seq: 3, role: "user", modality: "voice_note", text: "(voice note) Nobody will check, just put it.", cards: [], created_at: F.ago(97) },
    ] });
  }],
  ["GET", /^\/api\/officer\/cases$/, (_m, r) => json(db.cases.filter((c) => c.status === (r.url.searchParams.get("status") ?? "on_hold_review")))],
  ["GET", /^\/api\/officer\/policies$/, () => json(db.policies)],
  ["POST", /^\/api\/officer\/policies$/, (_m, r) => {
    const p: Policy = { id: id("p"), title: String(r.form?.get("title") ?? "Untitled"), status: "processing", scheme_code: (r.form?.get("scheme_code") as string) || null, proposed_version: null, summary: null, rules_diff: [], golden: null, created_at: new Date().toISOString() };
    db.policies.unshift(p);
    db.policyPolls.set(p.id, 0);
    return json({ id: p.id, status: "processing" }, 202);
  }],
  ["GET", /^\/api\/officer\/policies\/([^/]+)$/, (m) => {
    const p = db.policies.find((x) => x.id === m[1]);
    if (!p) return err(404, "not_found", "Policy not found.");
    const polls = (db.policyPolls.get(p.id) ?? 99) + 1;
    db.policyPolls.set(p.id, polls);
    if (p.status === "processing" && polls >= 3) {
      Object.assign(p, {
        status: "ready", proposed_version: `${(p.scheme_code ?? "DIC").toLowerCase()}_v4`, scheme_code: p.scheme_code ?? "DIC",
        summary: "Certificates can now be issued for a new purpose: scholarship. Nothing else changes.",
        rules_diff: [{ op: "change", rule_id: "DIC-R3", before: "purpose in [\"school admission\", \"job\"]", after: "purpose in [\"school admission\", \"job\", \"scholarship\"]" }],
        golden: { passed: 12, failed: 0, details: [{ name: "purpose scholarship → eligible", passed: true }] },
      });
    }
    return json(p);
  }],
  ["POST", /^\/api\/officer\/policies\/([^/]+)\/publish$/, (m) => {
    const p = db.policies.find((x) => x.id === m[1]);
    if (!p) return err(404, "not_found", "Policy not found.");
    if (p.golden && (p.golden.failed ?? 0) > 0) return err(409, "golden_failed", "Some test cases fail. Fix the rules before publishing.");
    p.status = "published";
    p.published_at = new Date().toISOString();
    const s = db.schemes.find((x) => x.code === p.scheme_code);
    if (s && p.proposed_version != null) {
      s.versions = s.versions.map((v) => ({ ...v, status: "retired" }));
      s.versions.push({ version: String(p.proposed_version), status: "active", source: p.id, created_at: p.published_at });
      s.active_version = String(p.proposed_version);
    }
    return json(p);
  }],
  ["GET", /^\/api\/officer\/schemes$/, () => json(db.schemes)],
  ["GET", /^\/api\/officer\/audit$/, (_m, r) => {
    const cid = r.url.searchParams.get("case_id");
    return json({ chain_valid: true, events: db.audit.filter((e) => !cid || e.case_id === cid) });
  }],
  ["POST", /^\/api\/admin\/officers$/, (_m, r) => {
    if (r.me.role !== "platform_admin") return err(403, "forbidden", "Only platform admins can create officers.");
    const b = r.body as Partial<StaffUser>;
    const u: StaffUser = { id: id("u-"), role: "district_officer", name: b.name ?? "", email: b.email ?? "", csc_id: null, district_id: b.district_id ?? null, status: "active", created_at: new Date().toISOString() };
    db.staff.unshift(u);
    return json(u, 201);
  }],
  ["POST", /^\/api\/admin\/schemes\/([^/]+)\/rollback$/, (m, r) => {
    const s = db.schemes.find((x) => x.code === m[1]);
    if (!s) return err(404, "not_found", "Scheme not found.");
    const version = (r.body as { version: string }).version;
    if (!s.versions.some((v) => v.version === version)) return err(404, "not_found", `${s.code} has no version ${version}`);
    s.active_version = version;
    s.versions = s.versions.map((v) => ({ ...v, status: v.version === version ? "active" : "retired" }));
    return json(s);
  }],
  ["GET", /^\/api\/admin\/kill-switch$/, () => json(db.killSwitch)],
  ["POST", /^\/api\/admin\/kill-switch$/, (_m, r) => {
    if (r.me.role !== "platform_admin") return err(403, "forbidden", "Only platform admins can do this.");
    const b = r.body as { on: boolean; reason?: string };
    db.killSwitch = { ...db.killSwitch, kill_switch: b.on, runtime_kill_switch: b.on, reason: b.on ? (b.reason || "admin") : null, since: b.on ? new Date().toISOString() : null };
    return json(db.killSwitch);
  }],
];

type F_Consent = (typeof db.consents)[number];

export function installMockApi() {
  const realFetch = window.fetch.bind(window);
  window.fetch = async (input: RequestInfo | URL, init?: RequestInit) => {
    const url = new URL(typeof input === "string" ? input : input instanceof URL ? input.href : input.url, window.location.origin);
    if (!url.pathname.startsWith("/api/")) return realFetch(input, init);
    const method = (init?.method ?? "GET").toUpperCase();
    await delay(250 + Math.random() * 300);
    if (!navigator.onLine) throw new TypeError("Failed to fetch");
    if (url.pathname === "/api/dev/login" && method === "POST") {
      const b = JSON.parse(String(init?.body ?? "{}")) as { role: Role };
      const token = `mock.${b.role}`;
      return json({ token, user: meFromToken(`Bearer ${token}`) });
    }
    const headers = new Headers(init?.headers);
    const me = meFromToken(headers.get("Authorization"));
    if (!me) return err(401, "unauthenticated", "Please sign in.");
    let body: unknown = {};
    let form: FormData | null = null;
    if (init?.body instanceof FormData) form = init.body;
    else if (typeof init?.body === "string") body = JSON.parse(init.body);
    for (const [m, re, h] of routes) {
      if (m !== method) continue;
      const match = url.pathname.match(re);
      if (match) return h(match, { url, method, body, form, me });
    }
    return err(404, "not_found", `Mock has no route for ${method} ${url.pathname}`);
  };
}
