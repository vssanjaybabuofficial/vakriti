import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "./AuthContext";
import { guard } from "./guards";
import { Skeleton } from "../components/ui";

/** Route guard: signed-in check plus the role rules in guards.ts. */
export function RequireRole({ children }: { children: ReactNode }) {
  const { status, me } = useAuth();
  const location = useLocation();
  if (status === "loading") {
    return (
      <div className="boot">
        <Skeleton lines={4} />
      </div>
    );
  }
  const g = guard(me?.role, location.pathname);
  if (!g.allow) return <Navigate to={g.redirect} replace />;
  return <>{children}</>;
}
