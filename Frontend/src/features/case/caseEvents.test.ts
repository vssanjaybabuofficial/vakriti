import { describe, expect, it } from "vitest";
import { caseEventsReducer, initialCaseEvents } from "./useCaseEvents";
import { mergeMessages, upsertTool } from "./useChat";

const ev = (type: string, data: Record<string, unknown>) => ({ type: "event" as const, msg: { type, data } });

describe("case event reducer", () => {
  it("upserts tool steps by name and keeps the last reason", () => {
    let s = caseEventsReducer(initialCaseEvents, ev("tool_call", { name: "save", status: "running", reason: "slow" }));
    s = caseEventsReducer(s, ev("tool_call", { name: "save", status: "done" }));
    expect(s.steps).toHaveLength(1);
    expect(s.steps[0]).toMatchObject({ name: "save", status: "done", reason: "slow" });
  });

  it("opens and closes the undo window", () => {
    let s = caseEventsReducer(initialCaseEvents, ev("readback", { id: "p1", readback: "Name X", state: "awaiting_confirmation" }));
    s = caseEventsReducer(s, ev("undo_window", { id: "p1", seconds: 10 }));
    expect(s.undo).toMatchObject({ proposalId: "p1", seconds: 10 });
    expect(s.proposal?.state).toBe("undo_window");
    s = caseEventsReducer(s, ev("proposal_state", { id: "p1", state: "committed" }));
    expect(s.undo).toBeNull();
    expect(s.proposal?.state).toBe("committed");
  });

  it("ignores unknown event types", () => {
    expect(caseEventsReducer(initialCaseEvents, ev("mystery", {}))).toBe(initialCaseEvents);
  });
});

describe("chat helpers", () => {
  it("upserts tool chips", () => {
    const t = upsertTool([{ name: "a", status: "running" }], { name: "a", status: "done" });
    expect(t).toEqual([{ name: "a", status: "done" }]);
  });
  it("merges messages by seq in order", () => {
    const m = (seq: number, text: string) => ({ seq, text, role: "user" as const, modality: "text" as const, cards: [], created_at: "" });
    expect(mergeMessages([m(2, "b"), m(1, "a")], [m(2, "B"), m(3, "c")]).map((x) => x.text)).toEqual(["a", "B", "c"]);
  });
});
