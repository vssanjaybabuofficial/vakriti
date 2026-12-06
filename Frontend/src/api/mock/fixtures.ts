// Realistic fictional fixtures for VITE_MOCK_API=true. "Demo State" only: no real schemes or departments.
import type {
  AuditEvent, CaseCard, ChatMessage, Client, Consent, Flag, Hitl, Notification, Policy, PortalLink, Scheme,
  SchemeVersions, StaffUser,
} from "../types";

const now = Date.now();
export const ago = (mins: number) => new Date(now - mins * 60_000).toISOString();

export const SCHEMES: Scheme[] = [
  {
    code: "DHAS", version: 1, kind: "claim", fee: 0,
    display_name: { en: "Demo Health Assurance Scheme (claim)", ta: "டெமோ சுகாதார உறுதித் திட்டம் (கோரிக்கை)", hi: "डेमो स्वास्थ्य आश्वासन योजना (दावा)" },
    fields: [
      { key: "beneficiary_name", type: "text", required: true, label: { en: "Patient name", ta: "நோயாளியின் பெயர்", hi: "मरीज़ का नाम" } },
      { key: "ration_card_number", type: "text", required: true, label: { en: "Ration card no", ta: "ரேஷன் அட்டை எண்", hi: "राशन कार्ड नंबर" } },
      { key: "district", type: "select", required: true, label: { en: "District", ta: "மாவட்டம்", hi: "ज़िला" } },
      { key: "mobile", type: "phone", required: true, label: { en: "Mobile number", ta: "கைபேசி எண்", hi: "मोबाइल नंबर" } },
      { key: "hospital", type: "select", required: true, label: { en: "Empanelled hospital", ta: "இணைக்கப்பட்ட மருத்துவமனை", hi: "सूचीबद्ध अस्पताल" } },
      { key: "package", type: "select", required: true, label: { en: "Procedure / package", ta: "சிகிச்சை / தொகுப்பு", hi: "इलाज / पैकेज" } },
      { key: "claim_amount", type: "number", required: true, label: { en: "Claim amount (Rs)", ta: "கோரும் தொகை (ரூ)", hi: "दावा राशि (रु)" } },
      { key: "annual_family_income", type: "number", required: true, label: { en: "Annual family income (Rs)", ta: "ஆண்டு குடும்ப வருமானம் (ரூ)", hi: "सालाना पारिवारिक आय (रु)" } },
    ],
    documents: [
      { type: "ration_card", required: true, label: { en: "Ration card", ta: "ரேஷன் அட்டை", hi: "राशन कार्ड" } },
      { type: "aadhaar", required: true, label: { en: "Aadhaar", ta: "ஆதார்", hi: "आधार" } },
      { type: "hospital_estimate", required: true, label: { en: "Hospital estimate", ta: "மருத்துவமனை மதிப்பீடு", hi: "अस्पताल का अनुमान" } },
      { type: "income_certificate", required: true, label: { en: "Income certificate", ta: "வருமானச் சான்றிதழ்", hi: "आय प्रमाण पत्र" } },
      { type: "affidavit", required: false, label: { en: "Self-declaration affidavit", ta: "சுய உறுதிமொழிப் பத்திரம்", hi: "स्व-घोषणा शपथ पत्र" } },
    ],
  },
  {
    code: "DEP", version: 2, kind: "pension", fee: 0,
    display_name: { en: "Demo Elderly Pension", ta: "டெமோ முதியோர் ஓய்வூதியம்", hi: "डेमो वृद्धावस्था पेंशन" },
    fields: [
      { key: "applicant_name", type: "text", required: true, label: { en: "Applicant name", ta: "விண்ணப்பதாரர் பெயர்", hi: "आवेदक का नाम" } },
      { key: "date_of_birth", type: "date", required: true, label: { en: "Date of birth", ta: "பிறந்த தேதி", hi: "जन्म तिथि" } },
      { key: "gender", type: "select", required: true, label: { en: "Gender", ta: "பாலினம்", hi: "लिंग" } },
      { key: "district", type: "select", required: true, label: { en: "District", ta: "மாவட்டம்", hi: "ज़िला" } },
      { key: "mobile", type: "phone", required: true, label: { en: "Mobile number", ta: "கைபேசி எண்", hi: "मोबाइल नंबर" } },
      { key: "annual_family_income", type: "number", required: true, label: { en: "Annual family income (Rs)", ta: "ஆண்டு குடும்ப வருமானம் (ரூ)", hi: "सालाना पारिवारिक आय (रु)" } },
      { key: "bank_account_number", type: "text", required: true, label: { en: "Bank account no", ta: "வங்கிக் கணக்கு எண்", hi: "बैंक खाता नंबर" } },
      { key: "ifsc", type: "text", required: true, label: { en: "IFSC code", ta: "IFSC குறியீடு", hi: "IFSC कोड" } },
      { key: "other_pension", type: "select", required: true, label: { en: "Receiving any other pension", ta: "வேறு ஓய்வூதியம் பெறுகிறாரா", hi: "क्या कोई और पेंशन मिलती है" } },
    ],
    documents: [
      { type: "aadhaar", required: true, label: { en: "Aadhaar", ta: "ஆதார்", hi: "आधार" } },
      { type: "age_proof", required: true, label: { en: "Age proof", ta: "வயதுச் சான்று", hi: "आयु प्रमाण" } },
      { type: "income_certificate", required: true, label: { en: "Income certificate", ta: "வருமானச் சான்றிதழ்", hi: "आय प्रमाण पत्र" } },
      { type: "bank_passbook", required: true, label: { en: "Bank passbook", ta: "வங்கிப் புத்தகம்", hi: "बैंक पासबुक" } },
    ],
  },
  {
    code: "DIC", version: 1, kind: "certificate", fee: 60,
    display_name: { en: "Demo Income & Community Certificate", ta: "டெமோ வருமானம் & சமூகச் சான்றிதழ்", hi: "डेमो आय और समुदाय प्रमाण पत्र" },
    fields: [
      { key: "applicant_name", type: "text", required: true, label: { en: "Applicant name", ta: "விண்ணப்பதாரர் பெயர்", hi: "आवेदक का नाम" } },
      { key: "father_or_spouse_name", type: "text", required: true, label: { en: "Father / spouse name", ta: "தந்தை / துணைவர் பெயர்", hi: "पिता / पति-पत्नी का नाम" } },
      { key: "address", type: "text", required: true, label: { en: "Address", ta: "முகவரி", hi: "पता" } },
      { key: "annual_family_income", type: "number", required: true, label: { en: "Annual family income (Rs)", ta: "ஆண்டு குடும்ப வருமானம் (ரூ)", hi: "सालाना पारिवारिक आय (रु)" } },
      { key: "purpose", type: "text", required: true, label: { en: "Purpose of certificate", ta: "சான்றிதழின் நோக்கம்", hi: "प्रमाण पत्र का उद्देश्य" } },
    ],
    documents: [
      { type: "aadhaar", required: true, label: { en: "Aadhaar", ta: "ஆதார்", hi: "आधार" } },
      { type: "ration_card", required: true, label: { en: "Ration card", ta: "ரேஷன் அட்டை", hi: "राशन कार्ड" } },
      { type: "address_proof", required: true, label: { en: "Address proof", ta: "முகவரிச் சான்று", hi: "पते का प्रमाण" } },
      { type: "income_proof", required: true, label: { en: "Income proof", ta: "வருமானச் சான்று", hi: "आय का प्रमाण" } },
    ],
  },
];

export const CLIENTS: Client[] = [
  { id: "01JCLMURUGESAN0000000001", name: "Murugesan K", phone: "+919000000001", language: "ta", district_id: "D-NORTH", csc_id: "CSC-N-001", created_at: ago(60 * 24 * 12), case_count: 2 },
  { id: "01JCLLAKSHMI00000000002", name: "Lakshmi Ammal", phone: "+919000000002", language: "ta", district_id: "D-NORTH", csc_id: "CSC-N-001", created_at: ago(60 * 24 * 6), case_count: 1 },
  { id: "01JCLSUNITA000000000003", name: "Sunita Devi", phone: "+919000000003", language: "hi", district_id: "D-NORTH", csc_id: "CSC-N-001", created_at: ago(60 * 24 * 3), case_count: 1 },
  { id: "01JCLVENKAT000000000004", name: "வெங்கடலட்சுமி இராமச்சந்திரன்", phone: "+919000000004", language: "ta", district_id: "D-NORTH", csc_id: "CSC-N-001", created_at: ago(60 * 26), case_count: 1 },
  { id: "01JCLABDUL0000000000005", name: "Abdul Rahim", phone: "+919000000005", language: "en", district_id: "D-NORTH", csc_id: "CSC-N-001", created_at: ago(60 * 5), case_count: 0 },
];

export const CASES: CaseCard[] = [
  {
    id: "01JCSDHAS0000000000000A1", client_id: CLIENTS[0].id, client_name: CLIENTS[0].name, scheme: "DHAS", scheme_version: 1,
    status: "draft_saved", created_at: ago(60 * 30), updated_at: ago(42),
    facts: { beneficiary_name: "Murugesan K", ration_card_number: "RC-DS-448812", district: "North District", mobile: "9000000001", hospital: "Riverside General Hospital", package: "Angioplasty", claim_amount: 90000, annual_family_income: 84000 },
    decision: { outcome: "eligible", cited_rules: ["DHAS-R1", "DHAS-R2", "DHAS-R3", "DHAS-R4", "DHAS-R5"], failed_rules: [], missing_documents: [] },
    documents: [
      { id: "d1", doc_type: "ration_card", status: "verified", holder_name: "Murugesan K", issues: [] },
      { id: "d2", doc_type: "aadhaar", status: "verified", holder_name: "Murugesan K", issues: [] },
      { id: "d3", doc_type: "hospital_estimate", status: "verified", holder_name: "Murugesan K", issues: [] },
      { id: "d4", doc_type: "income_certificate", status: "verified", holder_name: "K. Murugesan", issues: [] },
    ],
    risk: { score: 12, reasons: [] },
    portal_draft: { draft_ref: "DRF-8K2M4Q1Z", state: "DS", arn: null, status: "draft", portal_url: "/my/applications/DRF-8K2M4Q1Z" },
  },
  {
    id: "01JCSDEP00000000000000B2", client_id: CLIENTS[1].id, client_name: CLIENTS[1].name, scheme: "DEP", scheme_version: 2,
    status: "on_hold_review", created_at: ago(60 * 20), updated_at: ago(90),
    hold_reason: "Same bank passbook photo was used in another open case.",
    facts: { applicant_name: "Lakshmi Ammal", date_of_birth: "1958-03-14", gender: "Female", district: "North District", annual_family_income: 54000, other_pension: "no" },
    decision: { outcome: "eligible", cited_rules: ["DEP-R1", "DEP-R2", "DEP-R3", "DEP-R4"], failed_rules: [], missing_documents: [] },
    documents: [
      { id: "d5", doc_type: "aadhaar", status: "verified", holder_name: "Lakshmi Ammal", issues: [] },
      { id: "d6", doc_type: "bank_passbook", status: "needs_retake", holder_name: null, issues: ["Photo is blurred at the account number"] },
    ],
    risk: { score: 78, reasons: [{ kind: "duplicate_document", text: "Duplicate document: passbook image matches case 01JCSDEP…C7", score: 50 }, { kind: "fact_shopping", text: "Income changed after an ineligible result", score: 28 }] },
    portal_draft: null,
  },
  {
    id: "01JCSDIC00000000000000C3", client_id: CLIENTS[2].id, client_name: CLIENTS[2].name, scheme: "DIC", scheme_version: 1,
    status: "documents", created_at: ago(60 * 4), updated_at: ago(15),
    facts: { applicant_name: "Sunita Devi", father_or_spouse_name: "Ramesh Kumar", address: "12, Lake Road, North District", purpose: "School admission" },
    decision: { outcome: "needs_documents", cited_rules: ["DIC-R1", "DIC-R2"], failed_rules: [], missing_documents: ["income_proof", "address_proof"] },
    documents: [{ id: "d7", doc_type: "aadhaar", status: "verified", holder_name: "Sunita Devi", issues: [] }],
    risk: { score: 5, reasons: [] },
    portal_draft: null,
  },
  {
    id: "01JCSDHAS0000000000000D4", client_id: CLIENTS[0].id, client_name: CLIENTS[0].name, scheme: "DHAS", scheme_version: 1,
    status: "completed", created_at: ago(60 * 24 * 40), updated_at: ago(60 * 24 * 9),
    facts: { beneficiary_name: "Murugesan K", hospital: "Lakeside Heart Centre", package: "Cataract Surgery", claim_amount: 15000 },
    decision: { outcome: "eligible", cited_rules: ["DHAS-R1", "DHAS-R4"], failed_rules: [], missing_documents: [] },
    documents: [], risk: { score: 0, reasons: [] },
    portal_draft: { draft_ref: "DRF-2H7P0X9C", state: "DS", arn: "DS-DHAS-2026-04417", status: "completed", portal_url: "/my/applications/DRF-2H7P0X9C" },
  },
  {
    id: "01JCSDEP00000000000000E5", client_id: CLIENTS[3].id, client_name: CLIENTS[3].name, scheme: "DEP", scheme_version: 2,
    status: "intake", created_at: ago(60 * 2), updated_at: ago(60 * 2),
    facts: { applicant_name: "வெங்கடலட்சுமி இராமச்சந்திரன்" }, decision: null, documents: [], risk: null, portal_draft: null,
  },
];

export const CONSENTS: Consent[] = [
  { id: "cn1", client_id: CLIENTS[0].id, purpose: "assist", granted: true, language: "ta", text_version: "v1", created_at: ago(60 * 24 * 12) },
  { id: "cn2", client_id: CLIENTS[0].id, purpose: "portal_draft", granted: true, language: "ta", text_version: "v1", created_at: ago(60 * 24 * 12) },
  { id: "cn3", client_id: CLIENTS[1].id, purpose: "assist", granted: true, language: "ta", text_version: "v1", created_at: ago(60 * 24 * 6) },
];

export const PORTAL_LINKS: PortalLink[] = [
  { id: "pl1", client_id: CLIENTS[0].id, portal_user_ref: "PU-9000000001", status: "active", link_status: "active", scopes: "draft:write status:read", linked_at: ago(60 * 24 * 12), paused_until: null, revoked_at: null },
];

export const HITL: Hitl[] = [
  { id: "h1", case_id: CASES[2].id, kind: "field_entry", audience: "operator", prompt: "The voice agent could not hear the address clearly. Type the address as the citizen says it.", context: { field: "address", heard: "12 Lake Road" }, created_at: ago(14) },
  { id: "h2", case_id: CASES[0].id, kind: "escalation", audience: "operator", prompt: "Name on the income certificate (K. Murugesan) differs slightly from the ration card. Confirm it is the same person.", context: {}, created_at: ago(50) },
];

export const NOTIFICATIONS: Notification[] = [
  { id: "n1", kind: "status", title: "Application completed", body: "DS-DHAS-2026-04417 for Murugesan K is completed (paid).", case_id: CASES[3].id, read: false, created_at: ago(60 * 3) },
  { id: "n2", kind: "hold", title: "Case on hold", body: "Lakshmi Ammal's pension case needs a manual check of the original passbook.", case_id: CASES[1].id, read: false, created_at: ago(90) },
  { id: "n3", kind: "draft", title: "Draft saved", body: "Draft DRF-8K2M4Q1Z is ready for Murugesan K to verify and submit.", case_id: CASES[0].id, read: true, created_at: ago(42) },
];

export const MESSAGES: Record<string, ChatMessage[]> = {
  [CASES[0].id]: [
    { seq: 1, role: "user", modality: "text", text: "My father needs angioplasty at Riverside General Hospital. Can we claim it?", cards: [], created_at: ago(60 * 30) },
    {
      seq: 2, role: "assistant", modality: "text",
      text: "Yes. He is eligible for the Demo Health Assurance claim. I checked these rules.", created_at: ago(60 * 30 - 1),
      cards: [{ type: "eligibility", data: { scheme: "DHAS", outcome: "eligible", cited_rules: ["DHAS-R1", "DHAS-R2", "DHAS-R3", "DHAS-R4", "DHAS-R5"], failed_rules: [], missing_documents: [] } }],
    },
    {
      seq: 3, role: "assistant", modality: "text", text: "The draft is saved in his portal account.", created_at: ago(42),
      cards: [{ type: "draft_saved", data: { draft_ref: "DRF-8K2M4Q1Z", portal_url: "/my/applications/DRF-8K2M4Q1Z", left_for_citizen: ["Check every field on the portal", "Submit with the OTP sent to the citizen's phone"] } }],
    },
  ],
};

export const STAFF: StaffUser[] = [
  { id: "u-op1", role: "csc_operator", name: "Priya Natarajan", email: "op1@demo.local", csc_id: "CSC-N-001", district_id: "D-NORTH", status: "active", created_at: ago(60 * 24 * 90), last_active_at: ago(5) },
  { id: "u-op2", role: "csc_operator", name: "Senthil Kumar", email: "op2@demo.local", csc_id: "CSC-N-001", district_id: "D-NORTH", status: "active", created_at: ago(60 * 24 * 40), last_active_at: ago(60 * 26) },
  { id: "u-op3", role: "csc_operator", name: "Kavitha Balasubramaniam Venkataraman", email: "kavitha.balasubramaniam.venkataraman@north-market-esevai.demo.local", csc_id: "CSC-N-002", district_id: "D-NORTH", status: "blocked", blocked_reason: "Shared login with another person", created_at: ago(60 * 24 * 20), last_active_at: ago(60 * 24 * 3) },
  { id: "u-off1", role: "district_officer", name: "R. Anand", email: "officer.north@demo.local", csc_id: null, district_id: "D-NORTH", status: "active", created_at: ago(60 * 24 * 120), last_active_at: ago(2) },
  { id: "u-cit1", role: "citizen", name: "Murugesan K", email: null, phone: "+919000000001", csc_id: null, district_id: "D-NORTH", status: "active", created_at: ago(60 * 24 * 12), last_active_at: ago(60) },
];

export const FLAGS: Flag[] = [
  { id: "f1", user_id: "u-cit9", user_name: "Citizen +91 ••••• 0042", case_id: CASES[1].id, kind: "duplicate_document", score: 82, reasons: ["Passbook image hash matches another open case", "3 beneficiaries on one phone number in 7 days"], excerpt: "Please file pension for my aunt also, use same passbook…", created_at: ago(95), status: "open" },
  { id: "f2", user_id: "u-cit7", user_name: "Citizen +91 ••••• 0017", case_id: null, kind: "fraud_intent", score: 64, reasons: ["Asked to change income on the certificate to pass the limit"], excerpt: "Can you write income as 90,000 instead of 1,40,000? Nobody checks.", created_at: ago(60 * 6), status: "open" },
  { id: "f3", user_id: "u-op2", user_name: "Senthil Kumar", case_id: null, kind: "velocity", score: 51, reasons: ["41 claims in one day from CSC-N-001 (usual: 9)"], excerpt: "—", created_at: ago(60 * 22), status: "open" },
];

export const POLICIES: Policy[] = [
  {
    id: "p1", title: "Pension income limit revision 2026", status: "ready", scheme_code: "DEP", proposed_version: "dep_v3", created_at: ago(60 * 5),
    summary: "The income limit for the elderly pension goes up from ₹1,00,000 to ₹1,20,000 a year. People who already get a widow pension can now also apply.",
    rules_diff: [
      { op: "change", rule_id: "DEP-R2", before: "annual_family_income <= 100000", after: "annual_family_income <= 120000" },
      { op: "remove", rule_id: "DEP-R3", before: "other_pension == \"no\"", after: null },
      { op: "add", rule_id: "DEP-R6", before: null, after: "other_pension in [\"no\", \"widow\"]" },
    ],
    golden: { passed: 17, failed: 1, details: [
      { name: "age 61, income 1,10,000 → eligible", passed: true },
      { name: "age 59 → ineligible (DEP-R1)", passed: true },
      { name: "widow pension holder, income 40,000 → eligible", passed: true },
      { name: "old-age pension holder → ineligible", passed: false, message: "Expected ineligible, got eligible: DEP-R6 allows any value in list" },
    ] },
  },
  { id: "p2", title: "Hospital list update (Lakeside Heart Centre added)", status: "published", scheme_code: "DHAS", proposed_version: "dhas_v2", created_at: ago(60 * 24 * 14), published_at: ago(60 * 24 * 13), summary: "Adds one hospital to the empanelled list.", rules_diff: [{ op: "change", rule_id: "DHAS-R4", before: "hospital in list:hospitals_v1", after: "hospital in list:hospitals_v2" }], golden: { passed: 22, failed: 0, details: [] } },
];

export const SCHEME_VERSIONS: SchemeVersions[] = [
  { code: "DHAS", active_version: "dhas_v2", versions: [{ version: "dhas_v1", status: "retired", source: "yaml", created_at: ago(60 * 24 * 200) }, { version: "dhas_v2", status: "active", source: "p2", created_at: ago(60 * 24 * 13) }] },
  { code: "DEP", active_version: "dep_v2", versions: [{ version: "dep_v1", status: "retired", source: "yaml", created_at: ago(60 * 24 * 200) }, { version: "dep_v2", status: "active", source: "yaml", created_at: ago(60 * 24 * 60) }] },
  { code: "DIC", active_version: "dic_v1", versions: [{ version: "dic_v1", status: "active", source: "yaml", created_at: ago(60 * 24 * 200) }] },
];

export const DISTRICTS = [
  { id: "D-NORTH", name: "North District", state: "DS" },
  { id: "D-SOUTH", name: "South District", state: "DS" },
];
export const CSC_CENTRES = [
  { id: "CSC-N-001", name: "North Market e-Sevai", district_id: "D-NORTH" },
  { id: "CSC-N-002", name: "North Bus Stand e-Sevai", district_id: "D-NORTH" },
  { id: "CSC-S-001", name: "South Bus Stand e-Sevai", district_id: "D-SOUTH" },
];

export const AUDIT: AuditEvent[] = [
  { seq: 1, ts: ago(60 * 30), actor: "op1@demo.local", actor_role: "csc_operator", action: "case.created", case_id: CASES[0].id, hash: "9f2c…a1" },
  { seq: 2, ts: ago(60 * 30 - 1), actor: "agent", actor_role: "system", action: "eligibility.checked", case_id: CASES[0].id, detail: { outcome: "eligible", rules: ["DHAS-R1", "DHAS-R2"] }, hash: "41be…7c" },
  { seq: 3, ts: ago(44), actor: "op1@demo.local", actor_role: "csc_operator", action: "proposal.confirmed", case_id: CASES[0].id, hash: "c0d9…3e" },
  { seq: 4, ts: ago(42), actor: "agent", actor_role: "system", action: "portal.draft_saved", case_id: CASES[0].id, detail: { draft_ref: "DRF-8K2M4Q1Z" }, hash: "77aa…f0" },
  { seq: 5, ts: ago(90), actor: "guardian", actor_role: "system", action: "case.hold", case_id: CASES[1].id, detail: { score: 78 }, hash: "e3f1…02" },
  { seq: 6, ts: ago(30), actor: "officer.north@demo.local", actor_role: "district_officer", action: "flag.conversation_viewed", detail: { reason: "Checking duplicate passbook report" }, hash: "5b6c…9d" },
];
