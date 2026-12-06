# Security and fraud runbook

[← Back to README](../README.md) · [Contract](CONTRACT.md) · [Secrets](SECRETS.md)

This document explains how Vakriti protects accounts and data, and how it handles fraudulent claims. It also says what to do when something goes wrong.

---

## 1. Principles

1. **The agent only saves drafts.** A human submits the application and pays on the portal, after ticking a legal declaration.
2. **Rules decide eligibility.** The AI cannot change a rule outcome. An override needs an officer checkpoint with a stated reason.
3. **The AI never labels anyone a fraudster.** It detects, holds and explains; a human decides.
4. **Every action is recorded** in a hash-chained, PII-masked audit log, and `verify_chain` proves nobody has edited it.
5. **Least privilege everywhere:**
   - Users only see their own data (or their CSC's or district's).
   - The AI only sees the current user's cases.
   - Each service runs with its own service account.

---

## 2. Account protection

| Threat | Control |
|---|---|
| OTP brute force / SMS pumping | Firebase OTP throttling; SMS region limited to India; per-IP and per-user rate limits; alert on OTP spikes |
| Bots, emulators, modified apps | Firebase App Check with Play Integrity (Android) and reCAPTCHA Enterprise (web) |
| SIM-swap / stolen phone | A new-device login needs OTP. The old device and WhatsApp get a "New login" notice, and portal links pause for 24 h. |
| Sensitive actions on a hijacked session | Step-up OTP before linking the portal, downloading documents, changing the phone number or deleting data |
| Staff account takeover | Email and password plus **mandatory MFA**; accounts created only by a higher role; short sessions; instant token revocation on disable |
| Password guessing on the demo portal | Lockout after 5 wrong passwords or 3 wrong OTPs; scrypt password hashes; CSRF tokens; secure cookies |

## 3. Data access and protection

| Threat | Control |
|---|---|
| Reading other users' records (IDOR) | Central `authorize(user, action, resource)` on every endpoint; unguessable ULID ids; role × endpoint test matrix including ID-probing tests |
| AI leaking other users' data | The assistant's tool context is limited to the logged-in user's cases; no tool can list or read other users |
| Stolen portal token | Draft-only scope enforced by the portal server (no submit, pay or profile change); 15-minute access tokens; rotating refresh tokens encrypted with KMS; the citizen can revoke under *Connected apps* |
| Aadhaar exposure | Only the masked form and last 4 digits are stored; regex plus Verhoeff masking before anything is logged or persisted |
| Data at rest | Cloud SQL encryption; CMEK on document buckets; signed short-lived download URLs |
| Secrets | Secret Manager only, never in code or `.env` (`audit_env_file` warns) |
| Forged webhooks / tasks | HMAC on portal webhooks, `X-Hub-Signature-256` on WhatsApp, OIDC on `/tasks/*` |
| Prompt injection (WhatsApp exports, PDFs, policies) | Untrusted content is read by models **without tools**; a human reviews extracted items before they apply; policy rule changes are shown as a diff and run against golden cases; Model Armor screening |

## 4. Fraud and illegal claims

| Layer | What happens |
|---|---|
| 1. Refusal | Requests to fake income, forge documents or use someone else's identity are refused, and a `fraud_intent` flag is recorded |
| 2. Case checks (before any draft) | Fact shopping after an "ineligible" result; duplicate beneficiary; duplicate document (sha256 / perceptual hash); reused bill; tampering signs; out-of-range values; one phone applying for many people. These produce a **risk score with reasons**. |
| 3. Hold | High risk sets the status to `on_hold_review`. No draft is saved until a CSC operator or officer checks the originals and clears it (audited). |
| 4. Patterns | Velocity per account, CSC and day; CSCs with unusual amounts or many held cases. These become flags in the officer queue. |
| 5. Human and legal backstop | The applicant submits under a legal declaration. Officers can block accounts, hold all cases, or export an evidence file (facts, documents, audit chain) for the authorities. Nothing is reported automatically. |

**Fairness:**
- Users see "needs a manual check", never an accusation.
- Every block has a reason and an appeal path.
- Thresholds are reviewed monthly against false positives.
- Officers can open a full chat only after typing a reason, and that access is itself audited.

---

## 5. Detection: alerts to configure in Cloud Logging / Monitoring

| Alert | Suggested condition |
|---|---|
| Failed logins | More than 20 per 5 min from one IP, or more than 5 per user |
| ID probing | More than 30 HTTP 403/404 per 5 min from one user |
| OTP spike | More than 3× the 7-day baseline in 15 min |
| Bulk downloads | More than 50 document downloads per hour by one user |
| Off-hours admin actions | Officer or admin actions between 23:00 and 06:00 IST |
| Audit chain | `verify_chain` returns false for any case |
| Spend | Budget alerts at $50 / $150 / $250; the kill switch pauses Live voice |

---

## 6. Incident response

1. **Contain.** Disable the affected accounts (Firebase plus app block), revoke refresh tokens, and pause portal links. If needed, set `VAKRITI_KILL_SWITCH=true`.
2. **Assess.** Use the audit log (`/api/officer/audit`), Cloud Logging and `verify_chain` to see what was accessed or changed.
3. **Rotate.** Rotate the affected secrets in Secret Manager (`portal-client-secret`, `whatsapp-*`, `db-url` password, KMS key versions) and redeploy.
4. **Notify.**
   - Tell affected users in their language.
   - Report to **CERT-In within 6 hours** for reportable incidents.
   - Notify the **Data Protection Board** and affected people as the DPDP rules require.
5. **Recover.** Restore from Cloud SQL backups if data was changed. The hash chain shows which records were affected.
6. **Learn.** Write a post-mortem, add a test or alert that would have caught it, and update this runbook.

---

## 7. Secure development checklist

- [ ] `pip-audit` (Backend, Portal) and `npm audit` (Frontend, Mobile) clean, or with documented exceptions
- [ ] Dependabot (or similar) enabled; secret scanning on the repository
- [ ] Artifact Registry vulnerability scanning on images
- [ ] `/security-review` run on each phase's changes
- [ ] Role × endpoint authorisation tests pass
- [ ] OWASP ASVS L2 and OWASP Mobile Top 10 checklist completed before launch
- [ ] Penetration test of the demo deployment before any pilot
- [ ] No real government names, emblems or domains anywhere (portal is fictional; DEMO banner present; noindex)
