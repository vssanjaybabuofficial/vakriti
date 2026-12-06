import { describe, expect, it } from "vitest";
import { normalizeIndianMobile } from "./format";

describe("normalizeIndianMobile", () => {
  it("accepts the usual ways of writing an Indian mobile number", () => {
    expect(normalizeIndianMobile("9000000001")).toBe("+919000000001");
    expect(normalizeIndianMobile("90000 00001")).toBe("+919000000001");
    expect(normalizeIndianMobile("+91 90000-00001")).toBe("+919000000001");
    expect(normalizeIndianMobile("919000000001")).toBe("+919000000001");
    expect(normalizeIndianMobile("09000000001")).toBe("+919000000001");
  });
  it("rejects numbers that are not Indian mobiles", () => {
    expect(normalizeIndianMobile("")).toBeNull();
    expect(normalizeIndianMobile("12345")).toBeNull();
    expect(normalizeIndianMobile("5000000001")).toBeNull(); // mobiles start with 6-9
    expect(normalizeIndianMobile("+1 415 555 0100")).toBeNull();
    expect(normalizeIndianMobile("90000000011")).toBeNull();
  });
});
