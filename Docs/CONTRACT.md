# Vakriti 2.0 build contract

This is the single source of truth that the Backend, Portal, Frontend (web) and Mobile (Expo) builds follow. If code and this file disagree, fix the code. Change this file only with a note in `Docs/HANDOVER.md`.

The full plan lives at `~/.claude/plans/build-a-plan-to-logical-jellyfish.md`.

---

## 1. Roles

| Role | Where they work | Scope | How the account is created |
|---|---|---|---|
| `citizen` | Mobile app | Own clients, cases and conversations | Phone OTP self-signup |
| `csc_operator` | Web `/csc` | Every client and case with their `csc_id` | Created by `district_officer` |
| `district_officer` | Web `/officer` | Everything with their `district_id`. Can approve and clear holds, block users, publish policies. | Created by `platform_admin` |
| `platform_admin` | Web `/officer` (extra admin menu) | Everything. Creates officers, rolls back scheme versions. | Seeded |

A citizen gets one "self" client, created on first login.

### Auth

Every API call sends `Authorization: Bearer <token>`. The backend accepts two kinds of token:

1. **Firebase ID token** (production). Roles come from custom claims `{role, district_id, csc_id}` plus the `users` table.
2. **Dev token** (only when `VAKRITI_AUTH_MODE=dev`, the default when `VAKRITI_ENV=local`). Get one from `POST /api/dev/login`:
   - Body: `{"role":"citizen","phone":"+919000000001","name":"Murugesan"}`, or for staff `{"role":"csc_operator","email":"op1@demo.local","csc_id":"CSC-N-001","district_id":"D-NORTH"}`.
   - Response: `{token, user}`. The token is an HS256 JWT signed with the dev secret.

**Clients choose the login method this way:** if their Firebase config env vars are empty, they show a "Demo login" screen that calls `/api/dev/login`.

**WebSockets** send `{"type":"auth","token":"..."}` as the first frame. The server closes the connection with code 4401 if the token is invalid.

### Seed data (backend, local)

- **Districts:** `D-NORTH` "Chennai", `D-SOUTH` "Chengalpattu" (staff scoping units; the ids predate the names and stay because they are in issued tokens).
- **CSC centres:** `CSC-N-001` "T. Nagar e-Sevai" (D-NORTH), `CSC-S-001` "Chengalpattu Bus Stand e-Sevai" (D-SOUTH).

**Demo accounts,** created through dev login on demand:

| Account | Role | Scope |
|---|---|---|
| `admin@demo.local` | platform_admin | — |
| `officer.north@demo.local` | district_officer | D-NORTH |
| `op1@demo.local` | csc_operator | CSC-N-001 |
| `+919000000001` | citizen | — |

---

## 2. Services (schemes): fictional "Demo State" (state code `DS`)

There must be **no real state, department or scheme names anywhere**, including rule files, prompts, seed memory and UI text.

| code | Name | kind | Fee (fake payment) | Final status |
|---|---|---|---|---|
| `DHAS` | Demo Health Assurance Scheme (claim) | claim | ₹0 | `completed` (= paid) |
| `DEP` | Demo Elderly Pension | pension | ₹0 | `completed` (= sanctioned) |
| `DIC` | Demo Income & Community Certificate | certificate | ₹60 | `completed` (= issued) |

The backend scheme YAML files are `Backend/app/rules/schemes/dhas_v1.yaml`, `dep_v1.yaml` and `dic_v1.yaml`. Each one has these sections: `scheme`, `version`, `kind`, `display_name` (en/ta/hi), `state: DS`, `fields`, `readback`, `documents`, `rules`, `lists`, `maps`, `portal`, `intake_hints`.

### Portal form contract

The Portal must render these exact field `name`s, `id="f-<name>"` and `<label for="f-<name>">` texts, and the step titles. The backend portal agent maps fields by these values.

**DHAS** at `/services/DHAS/apply`:

| Step | Title | Fields (`name` → label) |
|---|---|---|
| 1 | "Beneficiary Details" | `beneficiary_name` → "Patient Name"; `ration_card_number` → "Ration Card No"; `district` → "District"; `mobile` → "Mobile Number" |
| 2 | "Treatment Details" | `hospital` → "Empanelled Hospital"; `package` → "Procedure / Package"; `claim_amount` → "Claim Amount (Rs)" |
| 3 | "Upload Documents" | `doc_ration_card` → "Ration Card"; `doc_aadhaar` → "Aadhaar"; `doc_hospital_estimate` → "Hospital Estimate"; `doc_income_certificate` → "Income Certificate"; `doc_affidavit` → "Self-Declaration Affidavit" (optional) |
| 4 | "Review" | — |

**DEP** at `/services/DEP/apply`:

| Step | Title | Fields |
|---|---|---|
| 1 | "Applicant Details" | `applicant_name` → "Applicant Name"; `date_of_birth` → "Date of Birth" (YYYY-MM-DD); `gender` → "Gender"; `district` → "District"; `mobile` → "Mobile Number" |
| 2 | "Income and Bank Details" | `annual_family_income` → "Annual Family Income (Rs)"; `bank_account_number` → "Bank Account No"; `ifsc` → "IFSC Code"; `other_pension` → "Receiving Any Other Pension" (yes/no) |
| 3 | "Upload Documents" | `doc_aadhaar` → "Aadhaar"; `doc_age_proof` → "Age Proof"; `doc_income_certificate` → "Income Certificate"; `doc_bank_passbook` → "Bank Passbook" |
| 4 | "Review" | — |

**DIC** at `/services/DIC/apply`:

| Step | Title | Fields |
|---|---|---|
| 1 | "Applicant Details" | `applicant_name` → "Applicant Name"; `father_or_spouse_name` → "Father / Spouse Name"; `date_of_birth` → "Date of Birth"; `address` → "Address"; `district` → "District"; `mobile` → "Mobile Number" |
| 2 | "Income Details" | `annual_family_income` → "Annual Family Income (Rs)"; `income_source` → "Main Source of Income"; `purpose` → "Purpose of Certificate"; `community` → "Community" (optional) |
| 3 | "Upload Documents" | `doc_aadhaar` → "Aadhaar"; `doc_ration_card` → "Ration Card"; `doc_address_proof` → "Address Proof"; `doc_income_proof` → "Income Proof" |
| 4 | "Review" | — |

**Step navigation buttons:**

| Button | id | Notes |
|---|---|---|
| Next | `#btn-next` | Saves the step to the draft |
| Back | `#btn-back` | |
| Save draft | `#btn-save-draft` | Shown on every step |
| Pay | `#btn-pay` | Review step; hidden for delegated sessions |
| Submit | `#btn-submit` | Review step; hidden for delegated sessions |

**Page markers:**
- After a successful save, the page shows `<span id="draft-ref">DRF-XXXXXXXX</span>` and `<div id="draft-saved">`.
- The step heading is `<h1 id="page-title">` holding the exact step title.
- Errors go in `#form-error`.
- Every page has a permanent banner `#demo-banner` reading "DEMO — not a government website. For testing only."
- Delegated sessions also show `#assistant-banner` reading "Assistant session – draft only".

**Upload limit:** each file must be 200 KB or less and in PDF, JPEG or PNG. Larger files get an error in `#form-error`.

**Districts** (select options): the 38 districts of Tamil Nadu, "Ariyalur" to "Virudhunagar", exactly as listed in `Backend/app/rules/districts.py` and `Portal/portal/forms.py`. **Hospitals** (DHAS): "Riverside General Hospital", "Hillview Medical College Hospital", "Lakeside Heart Centre". **Packages:**

| Package | Rate (Rs) |
|---|---|
| Cardiac CABG | 120000 |
| Angioplasty | 90000 |
| Knee Replacement | 80000 |
| Cataract Surgery | 15000 |
| Dialysis (per cycle) | 2500 |

**Example eligibility rules** (illustrative and fictional):
- **DHAS:** state DS; ration card present; income ≤ 120000; empanelled hospital; package covered; claim ≤ package rate.
- **DEP:** age ≥ 60 (from date_of_birth); income ≤ 100000; other_pension == "no"; bank account and IFSC present.
- **DIC:** applicant_name, address, purpose, income present; district in the list.

---

## 3. Application lifecycle

**Portal statuses:** `draft` → `submitted` → `under_review` → `query_raised` → `under_review` → `approved` → `completed`. A case can also go to `rejected`.

**Backend `CaseStatus` values:** `intake`, `eligibility`, `ineligible`, `documents`, `readback`, `on_hold_review`, `draft_saving`, `draft_saved`, `submitted`, `under_review`, `query_raised`, `approved`, `completed`, `rejected`, `failed`.

- The agent **only saves drafts**. A human submits and pays on the portal.
- The **ARN format** is `DS-<CODE>-2026-<5 digits>`.

---

## 4. Demo portal API (Portal service, default http://localhost:8090)

### Citizen login

Login uses the mobile number and password, then an OTP. With `PORTAL_DEV_OTP=true`, the OTP is shown on the page in `#dev-otp`. Registration is at `/register`. Seeded demo users:

| Mobile | Password |
|---|---|
| `9000000001` | `demo1234` |
| `9000000002` | `demo1234` |

### OAuth2 + PKCE (client `vakriti-assistant`)

**Allowed redirect URIs:** `vakriti://portal-linked`, `http://localhost:5173/portal-linked`, plus any listed in `PORTAL_EXTRA_REDIRECTS`.

**`GET /oauth/authorize`**
- Query: `response_type=code`, `client_id`, `redirect_uri`, `scope=draft:write status:read`, `state`, `code_challenge`, `code_challenge_method=S256`.
- Asks for login if needed, then shows a consent page: "Allow Vakriti assistant to prepare DRAFT applications and read their status. It can never submit, pay or change your profile."
- Then redirects to `redirect_uri?code&state`.

**`POST /oauth/token`** (form encoded)
- `grant_type=authorization_code`: `code`, `redirect_uri`, `client_id`, `client_secret`, `code_verifier`.
- `grant_type=refresh_token`: `refresh_token`, `client_id`, `client_secret`. Refresh tokens rotate.
- Response: `{access_token (JWT RS256, 15 min, aud="demo-portal", sub=portal user id, scope), token_type:"Bearer", expires_in, refresh_token (30 days), scope, portal_user_ref}`.

**Other endpoints:**

| Endpoint | What it does |
|---|---|
| `POST /oauth/revoke` | `token=...` revokes the token |
| `GET /.well-known/jwks.json` | Public signing keys |
| `POST /delegate/session` | Bearer token. Returns `{ticket, expires_in:60}` |
| `GET /delegate/enter?ticket=` | Sets a delegated session cookie, then redirects to `/my`. The delegated session is draft-only: `/pay`, `/submit` and `/profile` return 403. |
| `GET /api/v1/applications` | Bearer `status:read`. Returns `[{draft_ref, service_code, state, arn, status, updated_at, url}]` |
| `GET /api/v1/applications/{draft_ref}` | Same shape, one item |
| `/my/connected-apps` | Page where the citizen can revoke the link |

### Webhook to Vakriti

- `POST {PORTAL_VAKRITI_WEBHOOK_URL}`, default `http://localhost:8080/webhooks/portal`.
- Header `X-Portal-Signature: sha256=<hex HMAC of raw body with portal-webhook-secret>`.
- Body: `{event: "application.submitted"|"application.status_changed", draft_ref, arn, status, service_code, ts}`.

### Dev hooks (only when `PORTAL_ENV=local`)

| Endpoint | What it does |
|---|---|
| `POST /dev/clock/advance?days=7` | Moves the status clock forward |
| `POST /dev/chaos` | `{modes, rate, seed}`: same chaos modes as the old portal-mock (slow, rename, expire, error) |
| `GET /dev/otp-latest` | Returns the most recent OTP |

### Portal pages

`/` (services catalogue and announcements), `/services/{code}` (information page), `/services/{code}/apply` (steps), `/my` (my applications), `/my/applications/{draft_ref}` (view, edit, pay, submit), `/pay/{draft_ref}` (fake payment), `/submit/{draft_ref}` (declaration and OTP, then ARN), `/track` (status by ARN), `/help`, `/login`, `/register`, `/logout`.

---

## 5. Backend API (default http://localhost:8080)

Every endpoint needs auth unless marked *public*. The role is shown in brackets.

### Identity

| Endpoint | Role | Notes |
|---|---|---|
| `POST /api/dev/login` | public, dev only | Returns `{token, user}` |
| `GET /api/me` | any | Returns `{id, role, name, phone, email, language, district_id, csc_id, status, self_client_id}` |
| `PATCH /api/me` | any | `{name?, language?}` |
| `POST /api/me/devices` | any | `{push_token, platform}` |
| `POST /api/me/step-up` | any | `{otp_token}`; in dev, any value `123456` passes. Returns `{step_up_until}`. Required for portal linking, document downloads and data deletion. |
| `DELETE /api/me` | citizen | Deletes my data (needs step-up) |

### Schemes and consent

| Endpoint | Role | Notes |
|---|---|---|
| `GET /api/schemes` | public | `[{code, version, kind, display_name:{en,ta,hi}, fee, fields:[{key,type,required,label:{en,ta,hi}}], documents:[{type,required,label:{en,ta,hi}}]}]` |
| `GET /api/consents?client_id=` | any | |
| `POST /api/consents` | any | `{client_id, purpose: assist\|portal_draft\|wa_import\|notify, granted: bool, language, text_version}` |

### Clients

| Endpoint | Role | Notes |
|---|---|---|
| `GET /api/clients?q=` | csc_operator, officer | |
| `POST /api/clients` | csc_operator | `{name, phone, language, district_id}` |
| `GET /api/clients/{id}` | owner or scope | Returns the client plus cases, documents and consents |
| `PATCH /api/clients/{id}` | owner or scope | |

### Conversations (assistant)

**`POST /api/conversations`** takes `{client_id?, case_id?}` and returns `{id, client_id, case_id}`.

**`GET /api/conversations?client_id=`** lists conversations. **`GET /api/conversations/{id}/messages?after_seq=0`** returns `[{seq, role: user|assistant|system, modality: text|voice_note|live, text, cards:[], created_at}]`.

**`POST /api/conversations/{id}/messages`** takes `{text, idempotency_key}` and returns **SSE** (`text/event-stream`). Each event line is `event: <name>` then `data: <json>`:

| Event | Data |
|---|---|
| `user_message` | The stored user message |
| `delta` | `{text}`: a streamed piece of the assistant reply |
| `tool` | `{name, status: running\|done\|human\|failed, summary}` |
| `card` | `{type, data}`, where type is one of the list below |
| `done` | `{message}`: the final assistant message, with its cards |
| `error` | `{code, message}` |

**Card types:**
- `eligibility`: `{scheme, outcome, cited_rules, failed_rules, missing_documents}`
- `documents_needed`: `{documents:[{type,label}]}`
- `approval`: `{proposal_id, scheme, fields:[{key,label,value}], left_for_citizen:[...], readback}`
- `draft_saved`: `{draft_ref, portal_url, left_for_citizen}`
- `hold`: `{reason}`
- `link_portal`: `{}`
- `info`: `{text}`

**`POST /api/conversations/{id}/voice-note`** takes a multipart `audio` file (m4a, opus, ogg, webm or wav). It returns SSE: first `transcript` `{text, language}`, then the same events as above.

### Cases and documents

| Endpoint | Role | Notes |
|---|---|---|
| `GET /api/cases?client_id=&status=` | scoped | |
| `GET /api/cases/{id}` | scoped | Card: `{id, client_id, scheme, scheme_version, status, facts, decision, documents:[...], risk:{score, reasons}, portal_draft:{draft_ref,state,arn,status,portal_url}\|null, created_at}` |
| `GET /api/cases/{id}/timeline` | scoped | Masked audit events |
| `POST /api/cases/{id}/documents` | scoped | Multipart `file`, `doc_type?`. Returns `{id, doc_type, status: verified\|needs_retake\|unreadable, issues, holder_name, bytes}` |
| `GET /api/documents/{id}/download` | scoped, step-up for citizens | |
| `POST /api/cases/{id}/draft/propose` | scoped | Returns `{proposal_id, readback, fields, left_for_citizen}`; error 409 `{code}` if blocked (hold, no consent, no link…) |
| `POST /api/proposals/{id}/confirm` | scoped | `{confirmed: true, corrections?: {field: value}}` |
| `POST /api/proposals/{id}/undo` | scoped | |
| `POST /api/cases/{id}/clear-hold` | csc_operator, district_officer | `{note}`; audited |

### Portal links

| Endpoint | Role | Notes |
|---|---|---|
| `POST /api/portal-links/start` | scoped | `{client_id, redirect_uri}`, returns `{authorize_url}`; needs step-up for citizens |
| `POST /api/portal-links/complete` | scoped | `{code, state}`, returns the link |
| `GET /api/portal-links?client_id=` | scoped | |
| `DELETE /api/portal-links/{id}` | scoped | |

### Human checkpoints and notifications

| Endpoint | Role | Notes |
|---|---|---|
| `GET /api/hitl?case_id=` | scoped | `[{id, case_id, kind, audience, prompt, context}]` |
| `POST /api/hitl/{id}` | scoped | `{resolution}` |
| `GET /api/notifications` | any | |
| `POST /api/notifications/{id}/read` | any | |

### WhatsApp export import (csc_operator)

**`POST /api/imports/whatsapp`** takes multipart `file` (zip), `client_id`, `date_from`, `date_to` (YYYY-MM-DD), `sender?` and `consent_confirmed=true`. It returns `{id, status: processing}`.

**`GET /api/imports/{id}`** returns `{id, status: processing|ready|failed, summary, needs:[...], items:[...]}`. Each item is `{id, kind: fact|document|need|note, field?, value?, doc_type?, source:{ts, sender, text?, media?}, confidence, applied}`.

**`POST /api/imports/{id}/apply`** takes `{item_ids, case_id?, scheme?}` and returns `{case_id}`.

### Officer (district_officer scoped to district; platform_admin everything)

| Endpoint | Notes |
|---|---|
| `GET /api/officer/overview` | `{cases_total, by_status, by_scheme, drafts_saved, submitted, completed, on_hold, active_users_7d, flags_open, avg_days_to_submit}` |
| `GET /api/officer/analytics?group_by=scheme\|status\|csc\|week&from=&to=` | `[{key, count}]` |
| `GET /api/officer/users?role=&q=` | |
| `POST /api/officer/users` | `{role:"csc_operator", email, name, csc_id}` |
| `POST /api/officer/users/{id}/block` | `{reason}` |
| `POST /api/officer/users/{id}/unblock` | `{reason}` |
| `GET /api/officer/flags?status=open` | `[{id, user_id, case_id?, kind, score, reasons, excerpt, created_at, status}]` |
| `POST /api/officer/flags/{id}/resolve` | `{action: dismiss\|block\|hold_cases, note}` |
| `GET /api/officer/flags/{id}/conversation?reason=` | Audited access |
| `GET /api/officer/cases?status=on_hold_review` | |
| `GET /api/officer/policies` | |
| `POST /api/officer/policies` | Multipart `file`, `title`, `scheme_code?`. Returns `{id, status: processing}` |
| `GET /api/officer/policies/{id}` | `{id, title, status: processing\|ready\|published\|failed, summary, scheme_code, proposed_version, rules_diff:[{op:add\|change\|remove, rule_id, before, after}], golden:{passed, failed, details}}` |
| `POST /api/officer/policies/{id}/publish` | |
| `GET /api/officer/schemes` | `[{code, active_version, versions:[...]}]` |
| `GET /api/officer/audit?case_id=` | Returns `{chain_valid, events}` |
| `POST /api/admin/officers` | platform_admin: `{email, name, district_id}` |
| `POST /api/admin/schemes/{code}/rollback` | platform_admin: `{version}` |

### Webhooks and tasks

| Endpoint | Auth |
|---|---|
| `POST /webhooks/portal` | HMAC |
| `GET/POST /webhooks/whatsapp` | Signature |
| `POST /tasks/track`, `/tasks/export`, `/tasks/retention`, `/tasks/jobs` | OIDC, or a dev shared header in local mode |

### Realtime

- `WS /ws/events/{case_id}` streams case events: tool_call, case_card, hitl_open/resolved, readback, undo_window, proposal_state, agent_note, whatsapp_out.
- `WS /ws/voice/{case_id}` carries live voice as today: binary PCM16 16 kHz in, binary PCM16 24 kHz out, JSON control frames.
- Both send the auth frame first.

### Kept from before

`/healthz` (public) and `/api/metrics` (staff) are unchanged.

### Error format

`{"detail": {"code": "...", "message": "..."}}`, with HTTP 401, 403, 404, 409, 422 or 429.

---

## 6. Design brief (all UIs)

Audience: low-to-mid digital literacy citizens on budget Android phones, plus busy counter operators and district officers. The UI must be **simple, calm and trustworthy**.

- **Language:** Tamil, English and Hindi, chosen at first launch and switchable anytime. Use plain words with no jargon. Write short sentences.
- **Typography:** "Noto Sans" plus "Noto Sans Tamil" and "Noto Sans Devanagari" (one family across all three scripts).
  - Body 16 px web / 16 sp mobile, minimum.
  - Line height 1.5 or more; Tamil needs generous line height.
- **Colour** (Vakriti apps):
  - Primary: deep teal `#0F5F5C`, on-primary white.
  - Accent: saffron-amber `#E8A33D`, used sparingly.
  - Ink `#1B1F23`, muted `#5B6470`, surface `#FFFFFF`, background `#F6F7F5`, line `#E3E6E1`.
  - Success `#1E7B45`, warning `#B26A00`, danger `#B3261E`.
  - All contrast meets WCAG AA. Dark mode is optional.
- **Shape and spacing:** 4-px base scale (4/8/12/16/24/32/48); radius 12 for cards, 999 for pills; soft single-level shadow.
- **Touch and layout:** touch targets of 48 dp or more; one main action per screen; icons always paired with text.
- **Trust cues:**
  - Every AI decision shows **why** (rule ID or source).
  - Approval cards list exactly what will be filled.
  - "Left for you to do" lists are explicit.
  - Undo is always visible during the undo window.
- **States:** every list and screen has empty, loading (skeleton), offline and error states with a retry.
- **Demo portal:** a **different** formal look so nobody confuses it with the Vakriti apps.
  - Navy `#1F3A5F` header, white body, serif headings (e.g. "Noto Serif").
  - A permanent amber DEMO banner.
  - **No emblems, no flags and no real government names.**
- **Accessibility:** screen-reader labels, focus rings, no colour-only meaning, and respect for reduced motion.

---

## 7. Clarifications (phase 2)

Added by the backend phase-2 build. These refine section 5; nothing earlier is removed. Every error uses the section-5 format `{"detail": {"code", "message"}}`.

### Common error codes

| HTTP | code | When |
|---|---|---|
| 403 | `forbidden` | Outside the caller's role or scope (an officer of D-NORTH asking for D-SOUTH; a CSC operator or citizen calling `/api/officer/*`; anyone but a platform admin calling `/api/admin/*`) |
| 403 | `account_blocked` | Every request (and dev login) from a blocked account |
| 403 | `step_up_required` | Citizen without a recent step-up OTP (portal linking, document download, data deletion) |
| 409 | `consent_required` | Missing consent: `assist` for chat, `wa_import` for an export import (or pass `consent_confirmed=true`), `portal_draft` for drafts |
| 422 | `reason_required` / `note_required` | Block/unblock without a reason; conversation access without a reason (min 5 chars); `hold_cases` / `block` flag resolution without a note |

### Reference data and cases (all roles, scoped)

| Endpoint | Request | Response |
|---|---|---|
| `GET /api/districts` | — | `[{id, name, state}]`. Citizens and admins: all; officers and operators: their own district |
| `GET /api/csc-centres?district_id=` | — | `[{id, name, district_id}]`. Citizens and admins: all; officers: their district's centres; operators: their own centre |
| `POST /api/cases` | `{client_id?, scheme?}` (citizen: `client_id` defaults to the self client) | The case card. Officers get 403 (they review, they do not open cases) |
| `GET /api/cases?status=&client_id=&limit=` | — | Scoped list: `[{id, client_id, client_name, status, scheme, scheme_version, arn, beneficiary, risk_score, risk, hold_reason, channel, csc_id, district_id, created_at, updated_at}]` |
| `GET /api/hitl` | no `case_id` = every open checkpoint in scope | `[{id, case_id, kind, audience, prompt, context}]` |
| `GET /api/clients` | — | items also carry `case_count` |

`hold_reason` is set only while `status = on_hold_review` (an officer hold shows the officer's note). Portal links carry `status` (`pending|active|paused|revoked|failed`).

### WhatsApp export import (section 5, made precise)

- `POST /api/imports/whatsapp` (csc_operator, platform_admin) multipart: `file` (ZIP, ≤ `VAKRITI_WA_IMPORT_MAX_MB`, default 50), `client_id`, `date_from?`, `date_to?` (YYYY-MM-DD, inclusive), `sender?` (name or phone; default = every participant), `consent_confirmed` (`true` records the `wa_import` consent). Returns `{id, status: "processing"}`. Errors: 409 `consent_required`, 422 `not_a_zip|empty_file|file_too_large|bad_date|bad_date_range`.
- `GET /api/imports/{id}` returns `{id, client_id, case_id, status: processing|ready|failed, summary, needs:[label], items:[...], date_from, date_to, sender, error, created_at, expires_at}`. Item: `{id, kind: fact|document|need|note, field?, value?, doc_type?, text?, source:{ts, sender, text?, media?}, confidence, applied, bytes?, problem?, transcribed?}`. A voice note is a `note` item; offline its value says "transcription unavailable offline".
- `POST /api/imports/{id}/apply` `{item_ids, case_id?, scheme?}` returns `{case_id, applied:[item_id], rejected:{item_id_or_field: reason}, documents:[document]}`. Without `case_id` a new case is created (scheme from `scheme` or the first `need`). Errors: 409 `import_not_ready`, 422 `no_items|unknown_items|scheme_required|case_client_mismatch`.
- Parsing: Android (`12/05/26, 10:15 - Name: text`) and iOS (`[12/05/2026, 10:15:22 AM] Name: text`), 12 h/24 h, dd/mm vs mm/dd decided from the whole file (dd/mm unless a date only fits mm/dd), multi-line messages, `<Media omitted>`, `<attached: …>`, `… (file attached)`. Facts are extracted by a model with no tools (offline: the rule extractor). The ZIP and its media are deleted after `VAKRITI_RETENTION_WA_DAYS` (7) by `POST /tasks/retention`.

### Officer (district_officer = own district; platform_admin = all)

| Endpoint | Request | Response |
|---|---|---|
| `GET /api/officer/overview` | — | `{cases_total, by_status:{status:n}, by_scheme:{code:n}, drafts_saved, submitted, completed, on_hold, active_users_7d, flags_open, avg_days_to_submit:number\|null, district_id\|null, live_paused}` |
| `GET /api/officer/analytics?group_by=scheme\|status\|csc\|week&from=&to=` | dates YYYY-MM-DD, inclusive, on `created_at` | `[{key, count}]` (week key `2026-W49`, sorted by week; others by count desc). 422 `bad_group_by` |
| `GET /api/officer/users?role=&q=&status=` | — | `[StaffUser]` = `{id, role, name, email, phone, csc_id, district_id, status: active\|blocked, blocked_reason\|null, created_at, last_active_at}`. Citizens' phones are masked (`XXXXXX0001`). In scope: users of the district plus citizens with clients/cases there |
| `POST /api/officer/users` | `{role:"csc_operator", email, name?, csc_id}` (centre in the officer's district) | `StaffUser`. 409 `user_exists`, 422 `bad_csc\|bad_role\|bad_email`, 403 other district |
| `POST /api/officer/users/{id}/block` | `{reason}` | `StaffUser` (status `blocked`). Audited (`account_blocked` on the user's chain), row in `account_blocks`; Firebase revoke+disable only when `VAKRITI_AUTH_MODE=firebase`. Officers may block citizens and CSC operators; admins anyone but themselves. 409 `already_blocked` |
| `POST /api/officer/users/{id}/unblock` | `{reason}` | `StaffUser` (status `active`). 409 `not_blocked` |
| `GET /api/officer/flags?status=open\|resolved\|dismissed\|all&kind=` | default `open` | `[{id, user_id, user_name, client_id, case_id, district_id, kind, score:0-100, reasons:[text], excerpt, status, resolution, created_at, resolved_at}]`, highest score first |
| `POST /api/officer/flags/{id}/resolve` | `{action: dismiss\|block\|hold_cases, note}` (note required for block/hold_cases) | The flag. `dismiss` → `dismissed`; `block` → blocks `user_id` (`resolution.blocked_user`); `hold_cases` → the user's open cases (and the flag's case) go to `on_hold_review` (`resolution.held_cases`). 409 `flag_not_open` |
| `GET /api/officer/flags/{id}/conversation?reason=` | `reason` ≥ 5 chars | `{flag_id, conversation_id\|null, conversations:[id], messages:[message]}`. Each access is audited (`conversation_accessed` with the reason, on the flag's and the user's chains) |
| `GET /api/officer/cases?status=&scheme=` | — | Same items as `GET /api/cases` (scoped) |
| `GET /api/officer/policies` | — | `[Policy]` (own district + platform-wide) |
| `POST /api/officer/policies` | multipart `file` (PDF ≤ `VAKRITI_POLICY_MAX_MB`), `title`, `scheme_code?` | `{id, status:"processing"}`. 422 `not_a_pdf\|empty_file\|file_too_large\|title_required\|unknown_scheme` |
| `GET /api/officer/policies/{id}` | — | `Policy` = `{id, title, status: processing\|ready\|published\|failed, summary, scheme_code, district_id, proposed_version, rules_diff:[{op:add\|change\|remove, rule_id, before, after}], golden:{passed, failed, details:[{name, passed, message}], notes:[...]}\|null, notes, created_at, published_at}` |
| `POST /api/officer/policies/{id}/publish` | — | `Policy` (`published`). Only when every golden case passes (409 `golden_failed`; 409 `policy_not_ready`). Activates `proposed_version` (new cases pin it; cases in progress keep theirs) and stores `policy_chunks` (embeddings when available, keyword search otherwise) |
| `GET /api/officer/schemes` | — | `[{code, active_version, versions:[{version, status: active\|retired, source, created_at}]}]` |
| `GET /api/officer/audit?case_id=&limit=` | — | `{chain_valid, events:[{seq, ts, kind, action, actor, case_id, subject_type, subject_id, actor_user_id, payload (masked), hash}]}`. Without `case_id`: the latest events in scope, every chain they belong to re-verified |

Offline policy drafting reads explicit lines `R-XXX: <field> <op> <value>` (ops `lte gte eq age_gte present not_present in_list in_map`, aliases `<= >= = max min`) and `R-XXX: remove`; golden cases live in `Backend/app/rules/golden/<code>.yaml`.

### Admin (platform_admin only)

| Endpoint | Request | Response |
|---|---|---|
| `POST /api/admin/officers` | `{email, name?, district_id}` | `StaffUser` (role `district_officer`). 409 `user_exists`, 422 `bad_district` |
| `POST /api/admin/schemes/{code}/rollback` | `{version}` | `{code, active_version, versions}`. 404 unknown version |
| `GET /api/admin/kill-switch` | — | `{kill_switch, runtime_kill_switch, reason, since, last_budget_alert}` |
| `POST /api/admin/kill-switch` | `{on: bool, reason?}` | same shape; audited (`security:kill-switch` chain) |

### Abuse signals

Flags (`flags` table, score 0-100 with reasons, never an automatic block): `velocity_account` (messages or new cases per account per day), `velocity_csc` (cases per centre per day), `many_beneficiaries`, `repeated_ineligible`, `prompt_injection`, `abusive_language` (keyword rules), plus the claim-check kinds and `fraud_intent`. They run on each chat message (text, voice note, inbound WhatsApp) and each new case, and over all recently active accounts via `POST /tasks/abuse-scan` → `{users_scanned, signals, flags:[id]}`. One open flag per kind and subject is updated rather than duplicated.

### Webhooks and tasks (additions)

| Endpoint | Auth | Notes |
|---|---|---|
| `POST /webhooks/whatsapp` | `X-Hub-Signature-256` when `whatsapp-app-secret` is set | A text / audio / image / document from a known citizen phone becomes a message in their latest conversation (if it was active in the last `VAKRITI_WA_WINDOW_HOURS`, 24; otherwise a new conversation on the same client and case). The Meta message id is the idempotency key. Text gets the normal assistant turn (needs `assist` consent) and the reply goes back on WhatsApp (simulated without Meta credentials). Voice notes are transcribed (offline: stored as "voice note: transcription unavailable offline"); images/documents are attached to the conversation's case. Unknown numbers fall back to the prototype case lookup. Returns `{handled}` |
| `POST /webhooks/twilio/voice` | `X-Twilio-Signature` when secret `twilio-auth-token` is set (else local only) | Returns TwiML `<Connect><Stream url="wss://…/ws/ivr?key=…">` (plus `<Parameter name="key">`); when the kill switch is on, `<Say>…</Say><Hangup/>` |
| `POST /tasks/abuse-scan` | task auth | See above |
| `POST /tasks/budget-alert` | task auth | Pub/Sub push of a Cloud Billing budget notification (`{"message":{"data": base64 JSON}}`, or the bare JSON). When `alertThresholdExceeded` or cost/budget ≥ `VAKRITI_BUDGET_KILL_THRESHOLD` (1.0) the runtime kill switch turns on: `WS /ws/voice` answers `{type:"error", code:"live_paused"}` and closes 4503, `WS /ws/ivr` closes 4503. Returns `{kill_switch, tripped, cost, budget, threshold_exceeded, currency, budget_name}` |
| `POST /tasks/retention` | task auth | Now returns `{documents_deleted, wa_imports_purged}` |

### Live voice transcripts

Transcript lines of `WS /ws/voice/{case_id}` (and the `POST /api/cases/{id}/transcript` text fallback) are stored as messages with `modality: "live"` (citizen → `user`, Vakriti → `assistant`) in the case's latest conversation, created on first use.
