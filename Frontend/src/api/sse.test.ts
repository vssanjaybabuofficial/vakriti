import { describe, expect, it } from "vitest";
import { parseSSEData, SSEParser } from "./sse";

describe("SSEParser", () => {
  it("parses named events with JSON data", () => {
    const p = new SSEParser();
    const out = p.push('event: delta\ndata: {"text":"Hi"}\n\nevent: done\ndata: {"message":{}}\n\n');
    expect(out).toEqual([
      { event: "delta", data: '{"text":"Hi"}' },
      { event: "done", data: '{"message":{}}' },
    ]);
    expect(parseSSEData(out[0])).toEqual({ text: "Hi" });
  });

  it("handles events split across chunks at any position", () => {
    const text = 'event: tool\ndata: {"name":"check_eligibility","status":"running"}\n\nevent: delta\ndata: {"text":"ok"}\n\n';
    for (let cut = 1; cut < text.length; cut++) {
      const p = new SSEParser();
      const evs = [...p.push(text.slice(0, cut)), ...p.push(text.slice(cut)), ...p.end()];
      expect(evs.map((e) => e.event)).toEqual(["tool", "delta"]);
    }
  });

  it("supports CRLF and lone CR line endings, including CRLF split across chunks", () => {
    const p = new SSEParser();
    const a = p.push("event: a\r\ndata: 1\r");
    const b = p.push("\n\r\nevent: b\rdata: 2\r\r");
    expect([...a, ...b]).toEqual([{ event: "a", data: "1" }, { event: "b", data: "2" }]);
  });

  it("joins multi-line data, ignores comments and unknown fields, defaults the event name", () => {
    const p = new SSEParser();
    const out = p.push(": keep-alive\nretry: 100\ndata: line1\ndata:line2\nfoo: bar\n\n");
    expect(out).toEqual([{ event: "message", data: "line1\nline2" }]);
  });

  it("does not dispatch events without data and resets the event name", () => {
    const p = new SSEParser();
    expect(p.push("event: ping\n\ndata: x\n\n")).toEqual([{ event: "message", data: "x" }]);
  });

  it("delivers a trailing event without the final blank line on end()", () => {
    const p = new SSEParser();
    expect(p.push("event: done\ndata: {}")).toEqual([]);
    expect(p.end()).toEqual([{ event: "done", data: "{}" }]);
  });

  it("keeps the id field and returns raw strings for non-JSON data", () => {
    const p = new SSEParser();
    const [ev] = p.push("id: 7\ndata: plain text\n\n");
    expect(ev.id).toBe("7");
    expect(parseSSEData(ev)).toBe("plain text");
  });
});
