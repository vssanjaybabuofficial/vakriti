import { describe, expect, it } from "vitest";
import type { Consent } from "../../api/types";
import { isOpenCase, latestConsents } from "./useCitizen";

const c = (purpose: Consent["purpose"], granted: boolean, created_at: string): Consent => ({ client_id: "K1", purpose, granted, created_at });

describe("citizen helpers", () => {
  it("uses the newest consent record per purpose", () => {
    const latest = latestConsents([c("assist", true, "2026-12-01T10:00:00Z"), c("assist", false, "2026-12-02T10:00:00Z"), c("notify", true, "2026-12-01T09:00:00Z")]);
    expect(latest.assist?.granted).toBe(false);
    expect(latest.notify?.granted).toBe(true);
    expect(latest.portal_draft).toBeUndefined();
  });
  it("reopens unfinished applications only", () => {
    expect(isOpenCase({ status: "intake" })).toBe(true);
    expect(isOpenCase({ status: "draft_saved" })).toBe(true);
    expect(isOpenCase({ status: "query_raised" })).toBe(true);
    expect(isOpenCase({ status: "completed" })).toBe(false);
    expect(isOpenCase({ status: "ineligible" })).toBe(false);
  });
});
