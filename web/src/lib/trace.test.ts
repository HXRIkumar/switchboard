import { describe, expect, it } from "vitest";
import type { RunEvent } from "./api";
import { emptyTrace, reduceTrace } from "./trace";

const at = (ms: number) => new Date(Date.UTC(2026, 11, 14, 15, 0, 0, ms)).toISOString();
let seq = 0;
const event = (ms: number, type: string, fields: object = {}): RunEvent => ({ seq: ++seq, ts: at(ms), type, ...fields });
const llm = { role: "action", model: "gpt-6-luna", input_tokens: 100, cached_tokens: 40, output_tokens: 10, cost_usd: 0.001 };

function sample() {
  seq = 0;
  return [
    event(0, "run.started", { conversation_id: "conv_1", input: "Where is my order?" }),
    event(1, "step.started", { step: "action" }),
    event(2, "step.started", { step: "knowledge" }),
    event(500, "llm.call", { step: "action", ...llm, duration_ms: 480, source: "live" }),
    event(510, "tool.started", { step: "action", call_id: "c1", tool: "track_order", args: {} }),
    event(520, "tool.finished", { step: "action", call_id: "c1", tool: "track_order", ok: false, duration_ms: 10, error: { code: "IDENTITY_NOT_VERIFIED" } }),
    event(600, "retrieval", { step: "knowledge", hits: [] }),
    event(700, "step.finished", { step: "action", status: "ok", duration_ms: 699 }),
    event(800, "step.started", { step: "compose" }),
    event(900, "step.finished", { step: "compose", status: "ok", duration_ms: 100 }),
    event(901, "step.started", { step: "compose" }),
    event(950, "run.finished", { outcome: "answered" }),
  ];
}

describe("reduceTrace", () => {
  const trace = sample().reduce(reduceTrace, emptyTrace);

  it("keeps events of parallel steps apart", () => {
    const [action, knowledge] = trace.steps;
    expect(action.calls.map((c) => [c.kind, c.name, c.ok])).toEqual([["model", "action", true], ["tool", "track_order", false]]);
    expect(knowledge.events.map((e) => e.type)).toEqual(["retrieval"]);
    expect([action.status, knowledge.status]).toEqual(["ok", "running"]);
  });

  it("counts a step that runs twice as two visits", () => {
    expect(trace.steps.filter((s) => s.name === "compose").map((s) => [s.id, s.status])).toEqual([["compose-1", "ok"], ["compose-2", "running"]]);
  });

  it("adds up cost and tokens, and places a model call where it began", () => {
    expect([trace.cost, trace.modelCalls, trace.toolCalls]).toEqual([0.001, 1, 1]);
    expect(trace.tokens).toEqual({ input: 100, cached: 40, output: 10 });
    expect(trace.steps[0].calls[0].start).toBe(20);
  });

  it("ignores events it has already seen, as after a reconnect", () => {
    expect(sample().reduce(reduceTrace, trace)).toEqual(trace);
  });
});
