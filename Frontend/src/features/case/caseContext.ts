import { createContext, useContext } from "react";

export interface CaseCtx {
  caseId: string;
  clientId: string;
  scheme: string | null;
  /** Begin the visible undo window after a proposal is confirmed. */
  startUndo: (proposalId: string, seconds: number) => void;
  /** Start the portal OAuth link for this client. */
  linkPortal: () => void;
  linking: boolean;
}

export const CaseContext = createContext<CaseCtx | null>(null);

export function useCaseCtx(): CaseCtx {
  const c = useContext(CaseContext);
  if (!c) throw new Error("useCaseCtx outside CaseContext");
  return c;
}

export function portalHref(url: string | null | undefined, base: string): string | null {
  if (!url) return null;
  if (/^https?:\/\//i.test(url)) return url;
  return `${base}${url.startsWith("/") ? "" : "/"}${url}`;
}
