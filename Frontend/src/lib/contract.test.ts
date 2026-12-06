// Shapes and codes from the running backend (Backend/app serializers), not only the contract text.
import { describe, expect, it } from "vitest";
import { ApiError, isAccountBlocked, isConsentRequired, isStepUpError } from "../api/http";
import { canManageUser } from "../auth/guards";
import { docRefType, humanize, reasonText, reasonTexts, undoSecondsLeft, versionLabel } from "./format";

describe("risk reasons", () => {
  it("reads the backend's {kind, text, score} objects and legacy strings", () => {
    expect(reasonText({ kind: "phone_spread", text: "one mobile number is used by 5 different clients", score: 40 }))
      .toBe("one mobile number is used by 5 different clients");
    expect(reasonText({ kind: "duplicate_document", text: "" })).toBe("Duplicate document");
    expect(reasonText("Income changed")).toBe("Income changed");
  });
  it("dedupes and drops the hold reason already shown", () => {
    const reasons = [
      { kind: "duplicate_beneficiary", text: "same beneficiary", score: 50 },
      { kind: "duplicate_beneficiary", text: "same beneficiary", score: 50 },
      "other",
    ];
    expect(reasonTexts(reasons, "other")).toEqual(["same beneficiary"]);
  });
});

describe("undo window", () => {
  const base = { undo_seconds: 15 };
  it("uses undo_until from the confirm response", () => {
    const now = Date.parse("2026-12-06T10:00:00Z");
    expect(undoSecondsLeft({ ...base, state: "undo_window", undo_until: "2026-12-06T10:00:12Z" }, now)).toBe(12);
  });
  it("falls back to undo_seconds, and is 0 outside the window", () => {
    expect(undoSecondsLeft({ ...base, state: "undo_window", undo_until: null })).toBe(15);
    expect(undoSecondsLeft({ ...base, state: "awaiting_confirmation", undo_until: null })).toBe(0);
    expect(undoSecondsLeft({ ...base, state: "rejected", undo_until: null })).toBe(0);
  });
});

describe("document references", () => {
  it("accepts the eligibility card's {type, label} and the decision's plain types", () => {
    expect(docRefType({ type: "aadhaar", label: "Aadhaar" })).toBe("aadhaar");
    expect(docRefType("ration_card")).toBe("ration_card");
  });
  it("humanize never throws on unexpected values", () => {
    expect(humanize({ type: "x" } as unknown as string)).toBe("[object Object]");
    expect(humanize(null)).toBe("");
  });
});

describe("standard error codes", () => {
  it("matches the exact codes", () => {
    expect(isStepUpError(new ApiError(403, "step_up_required", ""))).toBe(true);
    expect(isStepUpError(new ApiError(403, "step_up_failed", ""))).toBe(false);
    expect(isAccountBlocked(new ApiError(403, "account_blocked", ""))).toBe(true);
    expect(isConsentRequired(new ApiError(409, "consent_required", ""))).toBe(true);
    expect(isConsentRequired(new ApiError(409, "no_consent", ""))).toBe(false);
  });
});

describe("phase-2 officer shapes (contract section 7)", () => {
  it("labels rule version ids like dhas_v2", () => {
    expect(versionLabel("dhas_v2")).toBe("v2");
    expect(versionLabel("dep_v12")).toBe("v12");
    expect(versionLabel(3)).toBe("v3");
    expect(versionLabel("custom-2026")).toBe("custom-2026");
    expect(versionLabel(null)).toBe("—");
  });
  it("offers block/unblock only where the backend allows it", () => {
    const officer = { id: "o1", role: "district_officer" as const };
    const admin = { id: "a1", role: "platform_admin" as const };
    expect(canManageUser(officer, { id: "c1", role: "citizen" })).toBe(true);
    expect(canManageUser(officer, { id: "op", role: "csc_operator" })).toBe(true);
    expect(canManageUser(officer, { id: "o2", role: "district_officer" })).toBe(false);
    expect(canManageUser(officer, { id: "a1", role: "platform_admin" })).toBe(false);
    expect(canManageUser(officer, { id: "o1", role: "district_officer" })).toBe(false);
    expect(canManageUser(admin, { id: "o2", role: "district_officer" })).toBe(true);
    expect(canManageUser(admin, { id: "a1", role: "platform_admin" })).toBe(false);
    expect(canManageUser(null, { id: "c1", role: "citizen" })).toBe(false);
  });
});
