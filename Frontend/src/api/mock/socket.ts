// Fake WebSocket for VITE_MOCK_API=true: replays a few case events so the workspace panels can be demoed.
import type { SocketLike } from "../ws";

class MockSocket implements SocketLike {
  readyState = 0;
  binaryType: BinaryType = "blob";
  onopen: ((ev: Event) => void) | null = null;
  onmessage: ((ev: MessageEvent) => void) | null = null;
  onclose: ((ev: CloseEvent) => void) | null = null;
  onerror: ((ev: Event) => void) | null = null;
  private timers: ReturnType<typeof setTimeout>[] = [];
  private path: string;

  constructor(path: string) {
    this.path = path;
    this.timers.push(setTimeout(() => {
      this.readyState = 1;
      this.onopen?.(new Event("open"));
    }, 150));
  }

  private emit(type: string, data: Record<string, unknown>, after: number) {
    this.timers.push(setTimeout(() => {
      if (this.readyState === 1) this.onmessage?.(new MessageEvent("message", { data: JSON.stringify({ type, data }) }));
    }, after));
  }

  send(data: string | ArrayBufferLike | Blob | ArrayBufferView) {
    if (typeof data !== "string") return;
    const msg = JSON.parse(data) as { type: string };
    if (msg.type !== "auth") return;
    if (this.path.startsWith("/ws/events/")) {
      this.emit("tool_call", { name: "load_case", status: "done" }, 200);
      this.emit("tool_call", { name: "check_documents", status: "done", reason: "4 of 4 verified" }, 500);
      this.emit("tool_call", { name: "risk_checks", status: "done" }, 800);
      this.emit("agent_note", { message: "Case loaded. Ask the citizen to confirm the details before saving a draft." }, 1100);
    } else if (this.path.startsWith("/ws/voice/")) {
      this.emit("voice_status", { state: "live" }, 300);
      this.emit("transcript", { speaker: "vakriti", text: "Vanakkam! I am listening. (Demo mode: no real audio.)" }, 900);
    }
  }

  close() {
    this.timers.forEach(clearTimeout);
    if (this.readyState === 3) return;
    this.readyState = 3;
    this.onclose?.(new CloseEvent("close", { code: 1000 }));
  }
}

export function createMockSocket(path: string): SocketLike {
  return new MockSocket(path);
}
