"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { useEffect, useReducer, useState } from "react";
import { api, followRun, type RunEvent } from "@/lib/api";
import { ago, ms, sentence, usd, words } from "@/lib/format";
import { emptyTrace, reduceTrace, type Call, type Step, type Trace } from "@/lib/trace";
import { Button, cx, Dot, Empty, Failed, Loading, OUTCOME_TONE, Pair, Passage, Section, Tag, useParam, type Tone } from "./ui";

export function Traces() {
  const [selected, select] = useParam("run");
  const { data, error } = useQuery({ queryKey: ["runs"], queryFn: api.runs, refetchInterval: 4_000 });
  return (
    <div className="flex h-full">
      <section aria-label="Runs" className={cx("scroll w-full shrink-0 border-r border-line md:w-72", selected && "max-md:hidden")}>
        <header className="sticky top-0 z-10 flex h-11 items-center border-b border-line bg-canvas px-3"><h1 className="font-medium">Runs</h1></header>
        {error ? <Failed error={error} /> : !data ? <Loading /> : data.length ? data.map((r) => (
          <button key={r.id} type="button" onClick={() => select(r.id)} aria-current={r.id === selected || undefined} className={cx("block w-full border-b border-line px-3 py-2 text-left transition-colors duration-150", r.id === selected ? "bg-hover" : "hover:bg-raised")}>
            <span className="flex items-center gap-2">
              <Dot tone={r.outcome ? OUTCOME_TONE[r.outcome] : "info"} live={r.status === "running"} />
              <span className="flex-1">{r.outcome ? sentence(r.outcome) : "Running"}</span>
              <span className="num text-faint">{ms(r.duration_ms)}</span>
            </span>
            <span className="mt-0.5 block truncate pl-3.5 text-soft">{r.message}</span>
            <span className="label block pl-3.5">{ago(r.started_at)} · {usd(r.cost_usd)}</span>
          </button>
        )) : <Empty title="No runs yet">Each customer message creates one.</Empty>}
      </section>
      {selected ? <Run key={selected} id={selected} onBack={() => select(null)} /> : <div className="flex-1 max-md:hidden"><Empty title="Pick a run">See every step, lookup and check behind a reply.</Empty></div>}
    </div>
  );
}

function Run({ id, onBack }: { id: string; onBack: () => void }) {
  const [trace, add] = useReducer(reduceTrace, emptyTrace);
  const [picked, pick] = useState<string | null>(null);
  useEffect(() => followRun(id, add), [id]);
  const open = trace.steps.find((s) => s.id === picked || s.calls.some((c) => c.id === picked)) ?? trace.steps.find((s) => s.name === "action") ?? trace.steps[0];
  const call = open?.calls.find((c) => c.id === picked);
  const end = trace.finished;
  if (!trace.began) return <div className="flex-1"><Loading /></div>;
  return (
    <div className="flex min-w-0 flex-1 max-lg:scroll max-lg:flex-col">
      <section aria-label="Run" className="scroll min-w-0 flex-1 max-lg:flex-none">
        <header className="border-b border-line px-4 py-3">
          <div className="flex items-start gap-3">
            <Button kind="quiet" className="-ml-2 md:hidden" onClick={onBack}>Back</Button>
            <p className="min-w-0 flex-1 text-base">{trace.input}</p>
            {end ? <Tag tone={OUTCOME_TONE[end.outcome] ?? "plain"}>{sentence(end.outcome)}</Tag> : <Tag tone="info">Running</Tag>}
          </div>
          <dl className="mt-3 flex flex-wrap gap-x-6 gap-y-1">
            {[["Time", ms(end?.duration_ms)], ["Cost", usd(trace.cost)], ["Model calls", trace.modelCalls], ["Tool calls", trace.toolCalls], ["Tokens in", trace.tokens.input.toLocaleString()], ["From cache", trace.tokens.cached.toLocaleString()], ["Tokens out", trace.tokens.output.toLocaleString()]].map(([k, v]) => (
              <div key={k}><dt className="label">{k}</dt><dd className="num">{v}</dd></div>
            ))}
          </dl>
          {trace.failure && <p className="mt-2 text-bad">{trace.failure}</p>}
          {trace.conversationId && <Link href={`/inbox?c=${trace.conversationId}`} className="label mt-2 inline-block underline-offset-2 hover:text-ink hover:underline">Open the conversation</Link>}
        </header>
        <Path trace={trace} open={open?.name} pick={(s) => pick(s.id)} />
        <Timeline trace={trace} picked={picked ?? open?.id ?? null} pick={pick} />
        {end && <Section title="Reply"><p className="max-w-2xl text-base whitespace-pre-wrap">{end.reply}</p></Section>}
      </section>
      <aside aria-label="Details" className="scroll w-full shrink-0 border-line max-lg:border-t lg:w-80 lg:border-l">
        {call ? <CallDetail call={call} /> : open ? <StepDetail step={open} /> : null}
      </aside>
    </div>
  );
}

// ---- the path through the graph ---------------------------------------------------------------

const COLUMNS = [["ingest"], ["triage"], ["knowledge", "action"], ["decide"], ["escalate"], ["compose"], ["review"]]; // sending is in the timeline; here it would only take room
const ROLE: Record<string, string> = {
  ingest: "checks input", triage: "what is asked", knowledge: "policies", action: "orders", decide: "in code",
  escalate: "to a person", compose: "writes", review: "checks", single: "everything",
}; // prettier-ignore

function Path({ trace, open, pick }: { trace: Trace; open?: string; pick: (step: Step) => void }) {
  const columns = trace.steps.some((s) => s.name === "single") ? [["ingest"], ["single"], ["review"]] : COLUMNS;
  return (
    <Section title="Path taken">
      <ol className="scroll -mx-1 flex items-center px-1 pb-1">
        {columns.map((names, n) => (
          <li key={names.join()} className="flex flex-1 items-center">
            {n > 0 && <span aria-hidden className={cx("h-px min-w-2 flex-1", names.some((x) => trace.steps.some((s) => s.name === x)) ? "bg-accent/60" : "bg-line-strong")} />}
            <span className="flex flex-col gap-1.5">
              {names.map((name) => {
                const visits = trace.steps.filter((s) => s.name === name);
                const last = visits.at(-1);
                return (
                  <button key={name} type="button" disabled={!last} onClick={() => last && pick(last)} aria-label={`${name}: ${last ? last.status : "not used"}`} className={cx("w-20 rounded-md border px-2 py-1 text-left text-xs transition-colors duration-150", !last ? "border-line opacity-40" : open === name ? "border-accent bg-accent-dim" : last.status === "error" ? "border-bad/60 hover:bg-hover" : "border-line-strong hover:bg-hover")}>
                    <span className="flex items-center gap-1.5">{sentence(name)}{last?.status === "running" && <Dot tone="info" live />}{visits.length > 1 && <span className="num text-wait" title="Ran more than once">×{visits.length}</span>}</span>
                    <span className="label block truncate">{last?.duration != null ? ms(last.duration) : ROLE[name]}</span>
                  </button>
                );
              })}
            </span>
          </li>
        ))}
      </ol>
    </Section>
  );
}

// ---- timeline ---------------------------------------------------------------------------------

function Timeline({ trace, picked, pick }: { trace: Trace; picked: string | null; pick: (id: string) => void }) {
  const total = Math.max(1, ...trace.steps.map((s) => s.start + (s.duration ?? 0)), ...trace.steps.flatMap((s) => s.calls.map((c) => c.start + (c.duration ?? 0))));
  const bar = (start: number, duration: number | null, color: string) => (
    <span className="relative h-full flex-1"><span className={cx("absolute top-1/2 h-1.5 min-w-0.5 -translate-y-1/2 rounded-sm", color)} style={{ left: `${(start / total) * 100}%`, width: `${((duration ?? total - start) / total) * 100}%` }} /></span>
  );
  const row = (id: string, name: React.ReactNode, duration: number | null, graphic: React.ReactNode, nested?: boolean) => (
    <li key={id}>
      <button type="button" onClick={() => pick(id)} aria-current={picked === id || undefined} className={cx("flex h-7 w-full items-center gap-3 rounded px-2 text-left", picked === id ? "bg-hover" : "hover:bg-raised")}>
        <span className={cx("w-44 shrink-0 truncate max-sm:w-32", nested && "pl-4 text-soft")}>{name}</span>
        {graphic}
        <span className="num w-14 shrink-0 text-right text-faint">{ms(duration)}</span>
      </button>
    </li>
  );
  return (
    <Section title="Timeline">
      <ol className="-mx-2">
        {trace.steps.flatMap((s) => [
          row(s.id, <>{sentence(s.name)}{s.visit > 1 && <span className="label"> again</span>}</>, s.duration, bar(s.start, s.duration, s.status === "error" ? "bg-bad" : "bg-soft/50")),
          ...s.calls.map((c) => row(c.id, c.kind === "model" ? "model" : c.name, c.duration, bar(c.start, c.duration, c.kind === "model" ? "bg-accent" : c.ok ? "bg-info" : "bg-bad"), true)),
        ])}
      </ol>
      <p className="label mt-2 flex gap-4"><Key tone="accent">Model</Key><Key tone="info">Tool</Key><Key tone="bad">Refused or failed</Key></p>
    </Section>
  );
}
const Key = ({ tone, children }: { tone: Tone; children: string }) => <span className="flex items-center gap-1.5"><Dot tone={tone} />{children}</span>;

// ---- details ----------------------------------------------------------------------------------

function CallDetail({ call }: { call: Call }) {
  const e = call.event;
  if (call.kind === "model")
    return (
      <Section title="Model call">
        <dl><Pair label="Role">{sentence(e.role)}</Pair><Pair label="Model"><span className="num">{e.model}</span></Pair>
          {[["Tokens in", e.input_tokens], ["From cache", e.cached_tokens], ["Tokens out", e.output_tokens]].map(([k, v]) => <Pair key={k} label={k}><span className="num">{v?.toLocaleString()}</span></Pair>)}
          <Pair label="Cost"><span className="num">{usd(e.cost_usd)}</span></Pair><Pair label="Time"><span className="num">{ms(e.duration_ms)}</span></Pair>
          <Pair label="Source">{e.source === "live" ? "Live" : e.source === "stub" ? "Stub" : "Recorded answer, not paid again"}</Pair></dl>
      </Section>
    );
  return (
    <>
      <Section title="Tool call" aside={e.replayed ? <Tag tone="info">Already applied, not repeated</Tag> : !call.ok ? <Tag tone="bad">Refused</Tag> : null}>
        <dl><Pair label="Tool"><span className="num">{e.tool}</span></Pair><Pair label="System">{sentence(e.server ?? "")}</Pair><Pair label="Acting as">{sentence(e.actor ?? "")}</Pair>
          {e.attempts > 1 && <Pair label="Attempts"><span className="num">{e.attempts}</span></Pair>}<Pair label="Time"><span className="num">{ms(call.duration)}</span></Pair></dl>
      </Section>
      {e.error && <Section title="Why it was refused"><p>{e.error.message}</p><p className="num mt-1 text-bad">{e.error.code}</p>{e.error.next_step && <p className="mt-1 text-soft">{e.error.next_step}</p>}</Section>}
      <Section title="Arguments"><Json value={e.args} /></Section>
      {e.data && <Section title="Result"><Json value={e.data} /></Section>}
    </>
  );
}

const Json = ({ value }: { value: unknown }) => <pre className="num scroll max-h-96 break-words whitespace-pre-wrap text-soft">{JSON.stringify(value, null, 2)}</pre>;

const VERDICT: Record<string, Tone> = { pass: "accent", flag: "wait", block: "bad" };

function StepDetail({ step }: { step: Step }) {
  const [passage, setPassage] = useState<string | null>(null);
  const checks = step.events.filter((e) => e.type === "guardrail");
  return (
    <>
      <Section title="Step" aside={<span className="num text-faint">{ms(step.duration)}</span>}>
        <p className="font-medium">{sentence(step.name)}</p>
        {!step.events.length && !step.calls.length && <p className="text-soft">Nothing to show for this step.</p>}
      </Section>
      {step.events.filter((e) => e.type !== "guardrail").map((e) => <Detail key={e.seq} event={e} openPassage={setPassage} />)}
      {!!checks.length && (
        <Section title="Checks">
          <ul className="space-y-1.5">{checks.map((c) => <li key={c.seq} className="flex items-start gap-2"><Tag tone={VERDICT[c.verdict]}>{sentence(c.verdict)}</Tag><span>{sentence(c.check)}{c.detail && <span className="block text-soft">{c.detail}</span>}</span></li>)}</ul>
        </Section>
      )}
      {passage && <Passage id={passage} onClose={() => setPassage(null)} />}
    </>
  );
}

function Detail({ event: e, openPassage }: { event: RunEvent; openPassage: (id: string) => void }) {
  switch (e.type) {
    case "triage":
      return (
        <Section title="Understood as">
          <div className="mb-2 flex flex-wrap gap-1">{e.intents.map((i: string) => <Tag key={i}>{words(i)}</Tag>)}{e.escalation !== "none" && <Tag tone="wait">{words(e.escalation)}</Tag>}</div>
          <dl><Pair label="Looks in the policies">{e.needs_knowledge ? "Yes" : "No"}</Pair><Pair label="Looks at orders">{e.needs_action ? "Yes" : "No"}</Pair><Pair label="Language">{e.language}</Pair></dl>
        </Section>
      );
    case "retrieval":
      return (
        <Section title="Passages found" aside={<span className="num text-faint">{ms(e.latency_ms)}</span>}>
          <ul className="label mb-2 space-y-0.5">{e.queries.map((q: string) => <li key={q} className="truncate" title={q}>{q}</li>)}</ul>
          <table className="w-full"><thead><tr className="label text-left"><th className="font-normal">Passage</th><th className="w-14 text-right font-normal">Meaning</th><th className="w-16 text-right font-normal">Keywords</th></tr></thead>
            <tbody>{e.hits.map((h: { id: string; heading: string; dense_rank: number | null; bm25_rank: number | null }) => (
              <tr key={h.id}><td className="max-w-0 py-0.5"><button type="button" onClick={() => openPassage(h.id)} className="block w-full truncate text-left hover:underline" title={h.heading}>{h.heading.split(" > ")[1]}</button></td><td className="num text-right text-faint">{h.dense_rank ?? "–"}</td><td className="num text-right text-faint">{h.bm25_rank ?? "–"}</td></tr>
            ))}</tbody></table>
        </Section>
      );
    case "policy_answer":
      return (
        <Section title="Facts with a checked quote">
          {e.facts.length ? <ul className="space-y-2">{e.facts.map((f: { fact: string; passage_id: string; quote: string }) => <li key={f.quote}>{f.fact}<button type="button" onClick={() => openPassage(f.passage_id)} className="label mt-0.5 block border-l-2 border-line-strong pl-2 text-left hover:text-ink">{f.quote}</button></li>)}</ul> : <p className="text-soft">None. {e.missing}</p>}
          {e.unverified_quotes > 0 && <p className="mt-2 text-wait">{e.unverified_quotes} dropped: the quote was not in the passage</p>}
        </Section>
      );
    case "action_report":
      return <Section title="Report"><p>{e.findings}</p>{e.question && <p className="mt-1 text-info">Needs to ask: {e.question}</p>}</Section>;
    case "decision":
      return <Section title="Decision"><p>{e.escalate ? `A specialist must take this: ${words(e.escalate)}` : "The assistant can answer this itself"}</p></Section>;
    case "escalation":
      return <Section title="Handed over" aside={<Tag tone={e.priority === "urgent" ? "bad" : "wait"}>{sentence(e.queue)}</Tag>}><p>{e.summary}</p>{e.recommended_action && <p className="mt-1 text-soft">{e.recommended_action}</p>}</Section>;
    case "draft":
      return <Section title={e.revision ? `Draft ${e.revision + 1}` : "Draft"}><p className="whitespace-pre-wrap">{e.reply}</p></Section>;
    case "review":
      return <Section title="Review" aside={<Tag tone={e.verdict === "approve" ? "accent" : "wait"}>{e.verdict === "approve" ? "Approved" : "Sent back"}</Tag>}>{e.issues.length ? <ul className="list-disc space-y-1 pl-4">{e.issues.map((i: string) => <li key={i}>{i}</li>)}</ul> : <p className="text-soft">No issues</p>}</Section>;
    case "message":
      return <Section title="Sent"><p className="whitespace-pre-wrap">{e.text}</p></Section>;
    default:
      return null;
  }
}
