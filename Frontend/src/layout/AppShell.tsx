import { useEffect, useLayoutEffect, useRef, useState } from "react";
import { NavLink, Outlet, useLocation } from "react-router-dom";
import { useTranslation } from "react-i18next";
import { useQuery } from "@tanstack/react-query";
import {
  Bell, BarChart3, ClipboardList, FileText, Flag, FolderOpen, Gauge, History, House, LogOut, Menu, MessageSquareShare, PauseCircle,
  Settings, ShieldCheck, Sun, UserPlus, UserRound, Users, X, type LucideIcon,
} from "lucide-react";
import { useAuth } from "../auth/AuthContext";
import { api } from "../api/endpoints";
import { Brand } from "./Brand";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { OfflineBanner } from "./OfflineBanner";

interface NavItem { to: string; label: string; icon: LucideIcon; badge?: number }

/**
 * One highlight behind the active menu item that glides to the new item on navigation, so the eye follows where
 * you went. Measured from the DOM (works with any router); re-measured when labels re-wrap (language change, resize).
 */
function useNavIndicator(path: string) {
  const nav = useRef<HTMLElement>(null);
  const hl = useRef<HTMLSpanElement>(null);
  useLayoutEffect(() => {
    const box = nav.current, bar = hl.current;
    if (!box || !bar) return;
    const place = () => {
      const active = box.querySelector<HTMLElement>(".nav-item.active");
      if (!active) { bar.style.opacity = "0"; return; }
      const top = active.getBoundingClientRect().top - box.getBoundingClientRect().top + box.scrollTop;
      bar.style.transform = `translateY(${top}px)`;
      bar.style.height = `${active.offsetHeight}px`;
      bar.style.opacity = "1";
    };
    place();
    // first placement is instant; only later moves glide
    const id = requestAnimationFrame(() => box.classList.add("hl-ready"));
    const ro = new ResizeObserver(place);
    ro.observe(box);
    return () => { cancelAnimationFrame(id); ro.disconnect(); };
  }, [path]);
  return { nav, hl };
}

export default function AppShell({ area }: { area: "citizen" | "csc" | "officer" }) {
  const { t } = useTranslation();
  const { me, signOut } = useAuth();
  const [open, setOpen] = useState(false);
  const location = useLocation();
  const indicator = useNavIndicator(location.pathname);
  const menuBtn = useRef<HTMLButtonElement>(null);

  const notifications = useQuery({ queryKey: ["notifications"], queryFn: () => api.notifications(), enabled: area !== "officer", refetchInterval: 60_000 });
  const unread = notifications.data?.filter((n) => !n.read).length ?? 0;

  useEffect(() => {
    setOpen(false);
    window.scrollTo(0, 0); // a new page starts at the top (the router keeps the old scroll position otherwise)
  }, [location.pathname]);

  useEffect(() => {
    if (!open) return;
    const onKey = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        setOpen(false);
        menuBtn.current?.focus();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open]);

  const citizenItems: NavItem[] = [
    { to: "/my/home", label: t("nav.home"), icon: House },
    { to: "/my/applications", label: t("nav.applications"), icon: FolderOpen },
    { to: "/my/notifications", label: t("nav.updates"), icon: Bell, badge: unread },
    { to: "/my/profile", label: t("nav.profile"), icon: UserRound },
  ];
  const citizen = area === "citizen";
  const areaLabel = t(`area.${area}`);

  const groups: { label?: string; items: NavItem[] }[] = citizen
    ? [{ items: citizenItems }]
    : area === "csc"
      ? [{
          items: [
            { to: "/csc/today", label: t("nav.today"), icon: Sun },
            { to: "/csc/clients", label: t("nav.clients"), icon: Users },
            { to: "/csc/import", label: t("nav.import"), icon: MessageSquareShare },
            { to: "/csc/notifications", label: t("nav.notifications"), icon: Bell, badge: unread },
            { to: "/csc/settings", label: t("nav.settings"), icon: Settings },
          ],
        }]
      : [
          {
            items: [
              { to: "/officer/overview", label: t("nav.overview"), icon: Gauge },
              { to: "/officer/analytics", label: t("nav.analytics"), icon: BarChart3 },
              { to: "/officer/flags", label: t("nav.flags"), icon: Flag },
              { to: "/officer/held", label: t("nav.held"), icon: PauseCircle },
              { to: "/officer/users", label: t("nav.users"), icon: ClipboardList },
              { to: "/officer/policies", label: t("nav.policies"), icon: FileText },
              { to: "/officer/audit", label: t("nav.audit"), icon: History },
              { to: "/officer/settings", label: t("nav.settings"), icon: Settings },
            ],
          },
          ...(me?.role === "platform_admin"
            ? [{ label: t("nav.adminGroup"), items: [{ to: "/officer/admin/officers", label: t("nav.officers"), icon: UserPlus }] }]
            : []),
        ];

  const scopeId = citizen ? null : me?.csc_id ?? me?.district_id ?? null;

  return (
    <div className={`shell${open ? " nav-open" : ""}${citizen ? " shell-citizen" : ""}`}>
      <a href="#main" className="skip-link">{t("a11y.skip")}</a>
      <header className="topbar">
        {citizen ? (
          <>
            <Brand area={areaLabel} />
            <span className="topbar-end"><LanguageSwitcher menu /></span>
          </>
        ) : (
          <>
            <button ref={menuBtn} type="button" className="icon-btn" aria-expanded={open} aria-controls="sidenav" onClick={() => setOpen((o) => !o)}
              aria-label={open ? t("nav.closeMenu") : t("nav.openMenu")}>
              {open ? <X aria-hidden size={22} /> : <Menu aria-hidden size={22} />}
            </button>
            <Brand area={areaLabel} />
          </>
        )}
      </header>
      <div className="scrim" onClick={() => setOpen(false)} aria-hidden />
      <aside id="sidenav" className="sidenav" aria-label={t("nav.main")}>
        <div className="sidenav-brand">
          <Brand area={areaLabel} />
        </div>
        <nav className="sidenav-nav" ref={indicator.nav}>
          <span className="nav-hl" ref={indicator.hl} aria-hidden />
          {groups.map((g, gi) => (
            <div key={gi} className="nav-group">
              {g.label && (
                <p className="nav-group-label">
                  <ShieldCheck aria-hidden size={14} />
                  <span>{g.label}</span>
                </p>
              )}
              <ul>
                {g.items.map((it) => (
                  <li key={it.to}>
                    <NavLink to={it.to} className="nav-item">
                      <it.icon aria-hidden size={20} />
                      <span className="nav-label">{it.label}</span>
                      {it.badge ? (
                        <span className="nav-badge">
                          {it.badge > 99 ? "99+" : it.badge}
                          <span className="sr-only"> {t("nav.unread")}</span>
                        </span>
                      ) : null}
                    </NavLink>
                  </li>
                ))}
              </ul>
            </div>
          ))}
        </nav>
        <div className="sidenav-foot">
          <div className="who">
            <p className="who-name" title={me?.name ?? me?.email ?? me?.phone ?? ""}>{me?.name ?? me?.email ?? me?.phone}</p>
            <p className="who-role">
              {me ? t(`role.${me.role}`) : ""}
              {scopeId ? <> · <span className="mono-inline">{scopeId}</span></> : me?.role === "platform_admin" ? ` · ${t("role.allDistricts")}` : null}
            </p>
          </div>
          <LanguageSwitcher compact />
          <button type="button" className="nav-item nav-signout" onClick={() => void signOut()}>
            <LogOut aria-hidden size={20} />
            <span className="nav-label">{t("action.signOut")}</span>
          </button>
        </div>
      </aside>
      <div className="main-col">
        <OfflineBanner />
        <main id="main" className="content" tabIndex={-1}>
          <Outlet />
        </main>
      </div>
      {citizen && (
        <nav className="tabbar" aria-label={t("nav.main")}>
          {citizenItems.map((it) => (
            <NavLink key={it.to} to={it.to} className="tabbar-item">
              <span className="tabbar-icon">
                <it.icon aria-hidden size={22} />
                {it.badge ? <span className="tabbar-badge">{it.badge > 99 ? "99+" : it.badge}<span className="sr-only"> {t("nav.unread")}</span></span> : null}
              </span>
              <span className="tabbar-label">{it.label}</span>
            </NavLink>
          ))}
        </nav>
      )}
    </div>
  );
}
