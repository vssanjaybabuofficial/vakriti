import { useMutation } from "@tanstack/react-query";
import { api } from "../../api/endpoints";
import { PORTAL_REDIRECT_URI } from "../../config";

const RETURN_KEY = "vakriti.portalLink.return";

/** Starts the OAuth link: the API returns the portal's authorize URL; we leave for it and come back on /portal-linked. */
export function useStartPortalLink(clientId: string, returnTo: string) {
  return useMutation({
    mutationFn: () => api.startPortalLink(clientId, PORTAL_REDIRECT_URI),
    onSuccess: ({ authorize_url }) => {
      try {
        sessionStorage.setItem(RETURN_KEY, JSON.stringify({ clientId, returnTo }));
      } catch {
        /* ignore */
      }
      window.location.assign(authorize_url);
    },
  });
}

export function takePortalLinkReturn(): { clientId: string; returnTo: string } | null {
  try {
    const raw = sessionStorage.getItem(RETURN_KEY);
    sessionStorage.removeItem(RETURN_KEY);
    return raw ? (JSON.parse(raw) as { clientId: string; returnTo: string }) : null;
  } catch {
    return null;
  }
}
