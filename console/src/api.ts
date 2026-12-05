export const API = import.meta.env.VITE_API ?? "";
const wsBase = () => (API || window.location.origin).replace(/^http/, "ws");

export type Json = Record<string, unknown>;

export async function api<T = Json>(path: string, init?: RequestInit & { json?: unknown }): Promise<T> {
  const res = await fetch(`${API}${path}`, {
    ...init,
    headers: init?.json !== undefined ? { "content-type": "application/json" } : init?.headers,
    body: init?.json !== undefined ? JSON.stringify(init.json) : init?.body,
  });
  if (!res.ok) throw new Error(`${res.status} ${await res.text()}`);
  return res.json() as Promise<T>;
}

export const eventsSocket = (topic: string) => new WebSocket(`${wsBase()}/ws/events/${topic}`);
export const voiceSocket = (caseId: string) => {
  const ws = new WebSocket(`${wsBase()}/ws/voice/${caseId}`);
  ws.binaryType = "arraybuffer";
  return ws;
};
