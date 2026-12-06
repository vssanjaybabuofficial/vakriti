import * as WebBrowser from 'expo-web-browser';

import { api } from '@/lib/api/endpoints';
import type { PortalLink } from '@/lib/api/types';
import { config } from '@/lib/config';

/**
 * The redirect can arrive twice on Android: as the auth-session result and as a deep link
 * routed to /portal-linked. Completing is single-flight per OAuth `state`.
 */
const inflight = new Map<string, Promise<PortalLink>>();

export function completePortalLink(code: string, state: string): Promise<PortalLink> {
  let p = inflight.get(state);
  if (!p) {
    p = api.portalLinkComplete(code, state);
    inflight.set(state, p);
    p.catch(() => inflight.delete(state));
  }
  return p;
}

export function parseRedirect(url: string): { code?: string; state?: string; error?: string } {
  const q = url.split('?')[1]?.split('#')[0] ?? '';
  const out: Record<string, string> = {};
  for (const part of q.split('&')) {
    if (!part) continue;
    const [k, v = ''] = part.split('=');
    out[decodeURIComponent(k)] = decodeURIComponent(v.replace(/\+/g, ' '));
  }
  return { code: out.code, state: out.state, error: out.error };
}

export type LinkOutcome = { kind: 'linked'; link: PortalLink } | { kind: 'cancelled' } | { kind: 'denied' };

/** start (needs step-up) -> portal login + consent in an auth session -> complete. */
export async function linkPortal(clientId: string): Promise<LinkOutcome> {
  const { authorize_url } = await api.portalLinkStart(clientId, config.portalRedirectUri);
  const res = await WebBrowser.openAuthSessionAsync(authorize_url, config.portalRedirectUri, {
    showInRecents: false,
  });
  if (res.type !== 'success') return { kind: 'cancelled' };
  const { code, state, error } = parseRedirect(res.url);
  if (error || !code || !state) return { kind: 'denied' };
  return { kind: 'linked', link: await completePortalLink(code, state) };
}
