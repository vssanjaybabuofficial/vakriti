import type { ConfirmResult, DocRef, RiskReason } from "../api/types";

/** Document type of a DocRef ("aadhaar" or {type: "aadhaar", label}). */
export function docRefType(d: DocRef): string {
  return typeof d === "string" ? d : d?.type ?? "";
}

/**
 * Seconds left in the undo window after POST /api/proposals/{id}/confirm, from the server's undo_until
 * (falls back to undo_seconds). 0 when the proposal is not in its undo window (e.g. rejected or corrected).
 */
export function undoSecondsLeft(r: Pick<ConfirmResult, "state" | "undo_seconds" | "undo_until"> | null | undefined, now = Date.now()): number {
  if (!r || r.state !== "undo_window") return 0;
  const until = r.undo_until ? Date.parse(r.undo_until) : NaN;
  if (Number.isFinite(until)) return Math.max(0, (until - now) / 1000);
  return Math.max(0, Number(r.undo_seconds) || 0);
}
import type { Tone } from "./tone";

/** Display text of a risk reason: the backend sends {kind, text, score}; older data may hold plain strings. */
export function reasonText(r: RiskReason | null | undefined): string {
  if (!r) return "";
  if (typeof r === "string") return r;
  return r.text || humanize(r.kind ?? "");
}

/** Reason texts without duplicates (and without `except`, e.g. the hold reason already shown). */
export function reasonTexts(reasons: RiskReason[] | null | undefined, except?: string | null): string[] {
  const out: string[] = [];
  for (const r of reasons ?? []) {
    const text = reasonText(r);
    if (text && text !== except && !out.includes(text)) out.push(text);
  }
  return out;
}

/** Human-readable message from an error, falling back when the server message is technical. */
export function errorMessage(error: unknown, fallback: string): string {
  if (error && typeof error === "object" && "message" in error) {
    const m = String((error as { message: unknown }).message ?? "");
    if (m && m.length < 200 && !/^(HTTP|http_)\s*\d|TypeError|Failed to fetch|NetworkError|Unexpected token|JSON/i.test(m)) return m;
  }
  return fallback;
}

export function describedBy(id: string, hint?: unknown, error?: unknown): string | undefined {
  if (error) return `${id}-error`;
  if (hint) return `${id}-hint`;
  return undefined;
}

const LOCALE: Record<string, string> = { en: "en-IN", ta: "ta-IN", hi: "hi-IN" };
export const locale = (lang: string) => LOCALE[lang] ?? "en-IN";

/** Indian grouping, Latin digits (operators and officers read Latin digits in all three UIs). */
export function formatNumber(n: number | null | undefined, lang = "en"): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  return new Intl.NumberFormat(`${locale(lang)}-u-nu-latn`, { maximumFractionDigits: 1 }).format(n);
}

export function formatCompact(n: number | null | undefined, lang = "en"): string {
  if (n === null || n === undefined || Number.isNaN(n)) return "—";
  if (Math.abs(n) < 100000) return formatNumber(n, lang);
  return new Intl.NumberFormat(`${locale(lang)}-u-nu-latn`, { notation: "compact", maximumFractionDigits: 1 }).format(n);
}

export function formatINR(v: unknown, lang = "en"): string {
  const n = typeof v === "number" ? v : typeof v === "string" && v.trim() !== "" && !Number.isNaN(Number(v)) ? Number(v) : null;
  if (n === null) return v === null || v === undefined || v === "" ? "—" : String(v);
  return `₹${formatNumber(n, lang)}`;
}

export function formatDate(iso: string | null | undefined, lang = "en"): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(`${locale(lang)}-u-nu-latn`, { day: "numeric", month: "short", year: "numeric" }).format(d);
}

export function formatDateTime(iso: string | null | undefined, lang = "en"): string {
  if (!iso) return "—";
  const d = new Date(iso);
  if (Number.isNaN(d.getTime())) return iso;
  return new Intl.DateTimeFormat(`${locale(lang)}-u-nu-latn`, { day: "numeric", month: "short", hour: "numeric", minute: "2-digit" }).format(d);
}

export function formatValue(key: string, v: unknown, lang = "en"): string {
  if (v === null || v === undefined || v === "") return "—";
  if (/amount|income|fee|rate/i.test(key)) return formatINR(v, lang);
  if (typeof v === "boolean") return v ? "Yes" : "No";
  if (Array.isArray(v)) return v.map(String).join(", ");
  if (typeof v === "object") return JSON.stringify(v);
  return String(v);
}

export function humanize(key: string | null | undefined): string {
  // Defensive: an unexpected server value (object, number) must never crash a page.
  const s = (typeof key === "string" ? key : key == null ? "" : String(key)).replace(/[_-]+/g, " ").trim();
  return s.charAt(0).toUpperCase() + s.slice(1);
}

const STATUS_TONE: Record<string, Tone> = {
  intake: "neutral", eligibility: "neutral", documents: "neutral", readback: "info", draft_saving: "info",
  draft_saved: "info", submitted: "primary", under_review: "primary", approved: "success", completed: "success",
  ineligible: "danger", rejected: "danger", failed: "danger", on_hold_review: "warning", query_raised: "warning",
  verified: "success", needs_retake: "warning", unreadable: "danger",
  active: "success", blocked: "danger", revoked: "neutral", paused: "warning",
  processing: "info", ready: "primary", published: "success",
  open: "warning", resolved: "neutral",
  eligible: "success", needs_documents: "warning",
};
export const statusTone = (s: string | null | undefined): Tone => (s ? STATUS_TONE[s] ?? "neutral" : "neutral");

/** Risk scores are 0-100; a fractional 0-1 value (some detectors) is scaled up so 0.5 does not show as "1". */
export function scoreOf(score: number | null | undefined): number {
  if (score == null || Number.isNaN(score)) return 0;
  const s = score > 0 && score < 1 ? score * 100 : score;
  return Math.max(0, Math.min(100, Math.round(s)));
}

export function riskTone(score: number): Tone {
  if (score >= 80) return "danger";
  if (score >= 50) return "warning";
  return "neutral";
}

export function newIdempotencyKey(): string {
  return typeof crypto !== "undefined" && "randomUUID" in crypto ? crypto.randomUUID() : `${Date.now()}-${Math.random().toString(36).slice(2)}`;
}

export function maskPhone(p: string | null | undefined): string {
  if (!p) return "—";
  const digits = p.replace(/\D/g, "");
  if (digits.length < 4) return p;
  return `${p.startsWith("+") ? "+" : ""}${digits.slice(0, digits.length - 10 > 0 ? digits.length - 10 : 0)} ••••• ${digits.slice(-4)}`.trim();
}

export function initials(name: string | null | undefined): string {
  const parts = (name ?? "").trim().split(/\s+/).filter(Boolean);
  // First grapheme, so Tamil/Devanagari vowel signs stay attached ("வெ", not "வ").
  const seg = typeof Intl !== "undefined" && "Segmenter" in Intl ? new Intl.Segmenter(undefined, { granularity: "grapheme" }) : null;
  const first = (w: string) => (seg ? seg.segment(w)[Symbol.iterator]().next().value?.segment : Array.from(w)[0]) ?? "";
  const chars = parts.slice(0, 2).map(first);
  return chars.join("").toUpperCase() || "?";
}

/** Rule version ids look like "dhas_v2" (GET /api/officer/schemes); show "v2" when they do, else the id as is. */
export function versionLabel(v: string | number | null | undefined): string {
  if (v === null || v === undefined || v === "") return "—";
  const m = /(?:^|_)v(\d+)$/i.exec(String(v));
  return m ? `v${m[1]}` : /^\d+$/.test(String(v)) ? `v${v}` : String(v);
}

/** Indian mobile numbers: accepts "90000 00001", "+91 90000 00001" or "919000000001"; returns E.164 or null. */
export function normalizeIndianMobile(raw: string): string | null {
  const digits = raw.replace(/\D/g, "");
  const local = digits.length === 12 && digits.startsWith("91") ? digits.slice(2) : digits.length === 11 && digits.startsWith("0") ? digits.slice(1) : digits;
  return /^[6-9]\d{9}$/.test(local) ? `+91${local}` : null;
}
