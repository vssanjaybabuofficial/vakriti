import { describe, expect, it } from "vitest";
import { areaForPath, canEnter, casePath, guard, homePath, safeNext } from "./guards";

describe("route guards", () => {
  it("sends each role home", () => {
    expect(homePath("csc_operator")).toBe("/csc/today");
    expect(homePath("district_officer")).toBe("/officer/overview");
    expect(homePath("platform_admin")).toBe("/officer/overview");
    expect(homePath("citizen")).toBe("/my/home");
  });

  it("maps paths to areas", () => {
    expect(areaForPath("/csc/clients/1")).toBe("csc");
    expect(areaForPath("/officer/flags")).toBe("officer");
    expect(areaForPath("/officer/admin/officers")).toBe("admin");
    expect(areaForPath("/officerx")).toBeNull();
    expect(areaForPath("/portal-linked")).toBeNull();
    expect(areaForPath("/my/cases/1")).toBe("citizen");
    expect(areaForPath("/mystery")).toBeNull();
  });

  it("enforces the role matrix", () => {
    expect(canEnter("csc_operator", "csc")).toBe(true);
    expect(canEnter("csc_operator", "officer")).toBe(false);
    expect(canEnter("district_officer", "officer")).toBe(true);
    expect(canEnter("district_officer", "csc")).toBe(false);
    expect(canEnter("district_officer", "admin")).toBe(false);
    expect(canEnter("platform_admin", "admin")).toBe(true);
    expect(canEnter("platform_admin", "csc")).toBe(false);
    expect(canEnter("citizen", "csc")).toBe(false);
    expect(canEnter("citizen", "officer")).toBe(false);
    expect(canEnter("citizen", "citizen")).toBe(true);
    expect(canEnter("csc_operator", "citizen")).toBe(false);
    expect(canEnter("district_officer", "citizen")).toBe(false);
    expect(canEnter(null, "csc")).toBe(false);
  });

  it("redirects signed-out users to login with next", () => {
    expect(guard(null, "/csc/today")).toEqual({ allow: false, redirect: "/login?next=%2Fcsc%2Ftoday" });
  });

  it("redirects wrong roles to their own home", () => {
    expect(guard("csc_operator", "/officer/overview")).toEqual({ allow: false, redirect: "/csc/today" });
    expect(guard("district_officer", "/officer/admin/officers")).toEqual({ allow: false, redirect: "/officer/overview" });
    expect(guard("citizen", "/csc/today")).toEqual({ allow: false, redirect: "/my/home" });
    expect(guard("citizen", "/officer/overview")).toEqual({ allow: false, redirect: "/my/home" });
    expect(guard("csc_operator", "/my/home")).toEqual({ allow: false, redirect: "/csc/today" });
    expect(guard("citizen", "/my/applications")).toEqual({ allow: true });
    expect(guard("platform_admin", "/officer/admin/officers")).toEqual({ allow: true });
    expect(guard("csc_operator", "/portal-linked")).toEqual({ allow: true });
  });

  it("only follows safe next paths", () => {
    expect(safeNext("csc_operator", "/csc/clients")).toBe("/csc/clients");
    expect(safeNext("csc_operator", "/officer/flags")).toBe("/csc/today");
    expect(safeNext("csc_operator", "//evil.example")).toBe("/csc/today");
    expect(safeNext("csc_operator", "https://evil.example")).toBe("/csc/today");
    expect(safeNext("district_officer", null)).toBe("/officer/overview");
    expect(safeNext("citizen", "/my/cases/C1")).toBe("/my/cases/C1");
    expect(safeNext("citizen", "/csc/clients")).toBe("/my/home");
  });

  it("opens cases in the right area", () => {
    expect(casePath("citizen", "C1")).toBe("/my/cases/C1");
    expect(casePath("csc_operator", "C1")).toBe("/csc/cases/C1");
  });
});
