// WebSockets with the contract's first-frame auth: {"type":"auth","token":"..."}.
// The server closes with 4401 when the token is invalid.
import { MOCK_API, wsBase } from "../config";
import { currentToken } from "./http";
import { createMockSocket } from "./mock/socket";

export const WS_AUTH_FAILED = 4401;

export interface SocketLike {
  readonly readyState: number;
  binaryType: BinaryType;
  onopen: ((ev: Event) => void) | null;
  onmessage: ((ev: MessageEvent) => void) | null;
  onclose: ((ev: CloseEvent) => void) | null;
  onerror: ((ev: Event) => void) | null;
  send(data: string | ArrayBufferLike | Blob | ArrayBufferView): void;
  close(code?: number, reason?: string): void;
}

export interface AuthSocketHandlers {
  onOpen?: (ws: SocketLike) => void;
  onMessage?: (ev: MessageEvent) => void;
  onClose?: (ev: CloseEvent) => void;
  onError?: () => void;
}

export interface AuthSocket {
  close(): void;
  send(data: string | ArrayBuffer): boolean;
  readonly socket: SocketLike | null;
}

export function openAuthSocket(path: string, handlers: AuthSocketHandlers, binary = false): AuthSocket {
  let ws: SocketLike | null = null;
  let closed = false;
  void (async () => {
    const token = await currentToken();
    if (closed) return;
    ws = MOCK_API ? createMockSocket(path) : (new WebSocket(`${wsBase()}${path}`) as SocketLike);
    if (binary) ws.binaryType = "arraybuffer";
    const sock = ws;
    sock.onopen = () => {
      sock.send(JSON.stringify({ type: "auth", token: token ?? "" }));
      handlers.onOpen?.(sock);
    };
    sock.onmessage = (ev) => handlers.onMessage?.(ev);
    sock.onclose = (ev) => handlers.onClose?.(ev);
    sock.onerror = () => handlers.onError?.();
  })();
  return {
    close() {
      closed = true;
      ws?.close();
    },
    send(data) {
      if (ws && ws.readyState === 1) {
        ws.send(data);
        return true;
      }
      return false;
    },
    get socket() {
      return ws;
    },
  };
}

export interface CaseEventMessage {
  type: string;
  data: Record<string, unknown>;
}

export function parseEventFrame(raw: unknown): CaseEventMessage | null {
  if (typeof raw !== "string") return null;
  try {
    const m = JSON.parse(raw) as { type?: unknown; data?: unknown };
    if (typeof m.type !== "string") return null;
    return { type: m.type, data: (m.data && typeof m.data === "object" ? m.data : {}) as Record<string, unknown> };
  } catch {
    return null;
  }
}
