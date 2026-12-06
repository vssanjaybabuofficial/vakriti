// Pure role-based routing rules (unit tested in guards.test.ts).
import type { Role } from "../api/types";

type Actor = { id: string; role: Role };
type Target = { id: string; role: Role | string };

/** Who may block/unblock whom (contract section 7): officers block citizens and CSC operators; platform admins
 * anyone; nobody themselves. Mirrors the backend so the UI does not offer actions that would get a 403. */
export function canManageUser(me: Actor | null | undefined, target: Target): boolean {
  if (!me || me.id === target.id) return false;
  if (me.role === "platform_admin") return true;
  return me.role === "district_officer" && (target.role === "citizen" || target.role === "csc_operator");
}

export type Area = "citizen" | "csc" | "officer" | "admin";

export const AREA_ROLES: Record<Area, readonly Role[]> = {
  citizen: ["citizen"],
  csc: ["csc_operator"],
  officer: ["district_officer", "platform_admin"],
  admin: ["platform_admin"],
};

export function canEnter(role: Role | null | undefined, area: Area): boolean {
  return !!role && AREA_ROLES[area].includes(role);
}

/** Where a signed-in user lands. Citizens get the /my area (the same flow as the Android app, phone-friendly). */
export function homePath(role: Role | null | undefined): string {
  if (role === "citizen") return "/my/home";
  if (role === "csc_operator") return "/csc/today";
  if (role === "district_officer" || role === "platform_admin") return "/officer/overview";
  return "/no-access";
}

/** Area for a path, or null for shared routes. /officer/admin/* needs platform_admin. */
export function areaForPath(pathname: string): Area | null {
  if (pathname === "/officer/admin" || pathname.startsWith("/officer/admin/")) return "admin";
  if (pathname === "/officer" || pathname.startsWith("/officer/")) return "officer";
  if (pathname === "/csc" || pathname.startsWith("/csc/")) return "csc";
  if (pathname === "/my" || pathname.startsWith("/my/")) return "citizen";
  return null;
}

/** Where a case opens for this role: citizens in their own area, everyone else in the CSC workspace. */
export function casePath(role: Role | null | undefined, caseId: string): string {
  return `${role === "citizen" ? "/my/cases" : "/csc/cases"}/${encodeURIComponent(caseId)}`;
}

export type GuardResult = { allow: true } | { allow: false; redirect: string };

export function guard(role: Role | null | undefined, pathname: string): GuardResult {
  if (!role) return { allow: false, redirect: `/login?next=${encodeURIComponent(pathname)}` };
  const area = areaForPath(pathname);
  if (area === null || canEnter(role, area)) return { allow: true };
  return { allow: false, redirect: homePath(role) };
}

/** Safe post-login redirect: only same-app paths the role may enter. */
export function safeNext(role: Role, next: string | null): string {
  if (!next || !next.startsWith("/") || next.startsWith("//")) return homePath(role);
  const g = guard(role, next);
  return g.allow && areaForPath(next) !== null ? next : homePath(role);
}
