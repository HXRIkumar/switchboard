/** Turns a run's events into what the trace shows. Pure, so a live run and one from last month go through the same code. */

import type { RunEvent } from "./api";

export interface Call {
  id: string;
  kind: "model" | "tool";
  name: string;
  start: number;
  duration: number | null;
  ok: boolean;
  event: RunEvent;
}

export interface Step {
  id: string;
  name: string;
  visit: number;
  start: number;
  duration: number | null; // null while running
  status: "running" | "ok" | "error";
  calls: Call[];
  events: RunEvent[];
}

export interface Trace {
  runId?: string;
  conversationId?: string;
  input: string;
  began: number | null;
  steps: Step[];
  finished: RunEvent | null;
  failure: string | null;
  cost: number;
  modelCalls: number;
  toolCalls: number;
  tokens: { input: number; cached: number; output: number };
  lastSeq: number;
}

export const emptyTrace: Trace = {
  input: "",
  began: null,
  steps: [],
  finished: null,
  failure: null,
  cost: 0,
  modelCalls: 0,
  toolCalls: 0,
  tokens: { input: 0, cached: 0, output: 0 },
  lastSeq: 0,
};

export function reduceTrace(trace: Trace, event: RunEvent): Trace {
  if (event.seq <= trace.lastSeq) return trace; // a reconnect may repeat an event
  const at = new Date(event.ts).getTime();
  const began = trace.began ?? at;
  const next: Trace = { ...trace, began, lastSeq: event.seq };
  const now = at - began;

  if (event.type === "run.started") return { ...next, conversationId: event.conversation_id, input: event.input };
  if (event.type === "run.finished") return { ...next, finished: event };
  if (event.type === "failure") return { ...next, failure: event.message };

  if (event.type === "step.started") {
    const visit = trace.steps.filter((s) => s.name === event.step).length + 1;
    const step: Step = { id: `${event.step}-${visit}`, name: event.step!, visit, start: now, duration: null, status: "running", calls: [], events: [] };
    return { ...next, steps: [...trace.steps, step] };
  }

  // Everything else belongs to the latest visit of its step.
  const index = trace.steps.findLastIndex((s) => s.name === event.step);
  if (index < 0) return next;
  const step = { ...trace.steps[index] };
  switch (event.type) {
    case "step.finished":
      step.duration = event.duration_ms;
      step.status = event.status;
      break;
    case "llm.call":
      next.cost += event.cost_usd;
      next.modelCalls += 1;
      next.tokens = {
        input: trace.tokens.input + event.input_tokens,
        cached: trace.tokens.cached + event.cached_tokens,
        output: trace.tokens.output + event.output_tokens,
      };
      // A recorded answer took no time now; its original duration would stretch past the step.
      step.calls = [...step.calls, modelCall(event, now, step.calls.length)];
      break;
    case "tool.started":
      next.toolCalls += 1;
      step.calls = [...step.calls, { id: event.call_id, kind: "tool", name: event.tool, start: now, duration: null, ok: true, event }];
      break;
    case "tool.finished":
      step.calls = step.calls.map((c) => (c.id === event.call_id ? { ...c, duration: event.duration_ms, ok: event.ok, event } : c));
      break;
    default:
      step.events = [...step.events, event];
  }
  next.steps = trace.steps.with(index, step);
  return next;
}

function modelCall(event: RunEvent, now: number, n: number): Call {
  const duration = event.source === "live" ? event.duration_ms : 0;
  return { id: `${event.step}-${event.seq}-${n}`, kind: "model", name: event.role, start: Math.max(0, now - duration), duration, ok: true, event };
}
