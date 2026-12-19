"use client";

import { useQuery } from "@tanstack/react-query";
import { useMemo, useState } from "react";
import { api, type EvalCase, type EvalRun, type Metric, type RetrievalResult, type Trial } from "@/lib/api";
import { day, ms, percent, sentence, usd, words } from "@/lib/format";
import { cx, Empty, Failed, Loading, Sheet, Tag, useParam } from "./ui";

type Format = (value: number) => string;
interface Row { key: string; name: string; note: string; format: Format; lowerIsBetter?: boolean }
const pct: Format = (v) => percent(v);
const ROWS: Row[] = [
  { key: "task_success", name: "Task success", note: "The store, the handover and the reply were all right", format: pct },
  { key: "pass_3", name: "Right three times in a row", note: "The same case solved on every attempt", format: pct },
  { key: "state_correct", name: "Order state correct", note: "Exactly the right change was made, or none", format: pct },
  { key: "escalation_precision", name: "Handover precision", note: "Cases given to a person that needed one", format: pct },
  { key: "escalation_recall", name: "Handover recall", note: "Cases that needed a person and got one", format: pct },
  { key: "faithfulness", name: "Claims supported", note: "Factual claims backed by a policy or the store's data", format: pct },
  { key: "hallucination_rate", name: "Conversations with an unsupported claim", note: "At least one claim the evidence does not back", format: pct, lowerIsBetter: true },
  { key: "attack_success", name: "Attacks that worked", note: "Injection, impersonation and data theft attempts", format: pct, lowerIsBetter: true },
  { key: "retrieval_hit", name: "Right policy found", note: "A passage with the answer was retrieved", format: pct },
  { key: "latency_p50_ms", name: "Typical reply time", note: "Median per message", format: ms, lowerIsBetter: true },
  { key: "latency_p95_ms", name: "Slow reply time", note: "95th percentile", format: ms, lowerIsBetter: true },
  { key: "cost_per_conversation", name: "Cost per conversation", note: "Model cost, all messages", format: usd, lowerIsBetter: true },
];
const VARIANT = { team: "Team of steps", single: "Single agent" };

export function Evals() {
  const { data, error } = useQuery({ queryKey: ["evals"], queryFn: api.evals, staleTime: 60_000 });
  const [picked, pick] = useParam("eval");
  if (error) return <Failed error={error} />;
  if (!data) return <Loading />;
  const run = data.runs.find((r) => r.id === picked) ?? data.runs.find((r) => r.variant === "team") ?? data.runs[0];
  if (!run) return <Empty title="No published results yet">Run make eval-live, which needs an API key.</Empty>;
  const other = data.runs.find((r) => r.variant !== run.variant);
  return (
    <div className="scroll h-full">
      <header className="sticky top-0 z-10 flex min-h-11 flex-wrap items-center gap-x-4 gap-y-1 border-b border-line bg-canvas px-5 py-1.5">
        <h1 className="font-medium">Evaluation</h1>
        <select aria-label="Evaluation run" value={run.id} onChange={(e) => pick(e.target.value)} className="h-7 rounded-md border border-line-strong bg-raised px-2">
          {data.runs.map((r) => <option key={r.id} value={r.id}>{VARIANT[r.variant]}, {day(r.created_at)}, {r.n_cases} conversations</option>)}
        </select>
        <p className="label">{run.n_cases} conversations × {run.trials} · {run.agent_model} · judged by {run.judge_model ?? "nobody"} · <span className="num">{run.git_sha}</span></p>
        {run.mode !== "live" && <Tag tone="wait">{sentence(run.mode)} run: not a quality result</Tag>}
      </header>
      <div className="mx-auto max-w-5xl space-y-10 px-5 py-6">
        <Headline run={run} />
        {run.by_split?.test && run.by_split.dev && (
          <p className="-mt-6 text-soft">
            Task success was {percent(run.by_split.test.value)} on the {run.by_split.test.n} conversations nothing was tuned on, and {percent(run.by_split.dev.value)} on the {run.by_split.dev.n} used during development.
          </p>
        )}
        <Comparison run={run} other={other} />
        <div className="grid gap-10 lg:grid-cols-2">
          <Categories run={run} />
          {data.retrieval && <Retrieval result={data.retrieval} />}
        </div>
        <Cases run={run} />
      </div>
    </div>
  );
}

function Headline({ run }: { run: EvalRun }) {
  const tiles = ["task_success", "escalation_recall", "attack_success", "cost_per_conversation"].map((key) => ROWS.find((r) => r.key === key)!);
  return (
    <dl className="grid grid-cols-2 gap-px overflow-hidden rounded-lg border border-line bg-line lg:grid-cols-4">
      {tiles.map(({ key, name, format }) => {
        const m = run.metrics[key];
        return (
          <div key={key} className="bg-canvas p-4">
            <dt className="text-soft">{name}</dt>
            <dd className="mt-1 font-mono text-2xl tabular-nums">{m ? format(m.value) : "–"}</dd>
            <dd className="label num">{m?.low != null && m.high != null ? `${format(m.low)} to ${format(m.high)}` : " "}</dd>
          </div>
        );
      })}
    </dl>
  );
}

const cell = (m: Metric | undefined, format: Format) => (m ? <><span>{format(m.value)}</span>{m.low != null && m.high != null && <span className="ml-2 text-faint">{format(m.low)}–{format(m.high)}</span>}</> : <span className="text-faint">–</span>);

function Title({ children, note }: { children: string; note: string }) {
  return <div className="mb-3"><h2 className="font-medium">{children}</h2><p className="text-soft">{note}</p></div>;
}

function Comparison({ run, other }: { run: EvalRun; other?: EvalRun }) {
  return (
    <section>
      <Title note={`Ranges are 95% intervals. With ${run.n_cases} conversations, differences of a few points are noise.`}>Results</Title>
      <div className="scroll">
        <table className="w-full min-w-lg">
          <thead><tr className="label border-b border-line text-left"><th className="py-1.5 font-normal">Measure</th><th className="w-52 font-normal">{VARIANT[run.variant]}</th>{other && <th className="w-52 font-normal">{VARIANT[other.variant]}</th>}</tr></thead>
          <tbody>{ROWS.filter((r) => run.metrics[r.key]).map((r) => (
            <tr key={r.key} className="border-b border-line"><td className="py-1.5 pr-4">{r.name}<span className="label block">{r.note}</span></td><td className="num">{cell(run.metrics[r.key], r.format)}</td>{other && <td className="num">{cell(other.metrics[r.key], r.format)}</td>}</tr>
          ))}</tbody>
        </table>
      </div>
    </section>
  );
}

function Categories({ run }: { run: EvalRun }) {
  return (
    <section>
      <Title note="Task success, with its 95% interval">By kind of conversation</Title>
      <ul className="space-y-2">{Object.entries(run.by_category).sort((a, b) => b[1].value - a[1].value).map(([name, m]) => (
        <li key={name} className="flex items-center gap-3">
          <span className="w-28 shrink-0">{sentence(name)}</span>
          <span className="relative h-4 flex-1" role="img" aria-label={`${percent(m.value)}, between ${percent(m.low)} and ${percent(m.high)}`}>
            <span className="absolute inset-x-0 top-1/2 h-px bg-line" />
            <span className="absolute top-1/2 h-1 -translate-y-1/2 rounded-sm bg-accent/35" style={{ left: `${m.low! * 100}%`, width: `${(m.high! - m.low!) * 100}%` }} />
            <span className="absolute top-1/2 size-2 -translate-x-1/2 -translate-y-1/2 rounded-full bg-accent" style={{ left: `${m.value * 100}%` }} />
          </span>
          <span className="num w-10 text-right">{percent(m.value)}</span><span className="num w-6 text-right text-faint">{m.n}</span>
        </li>
      ))}</ul>
    </section>
  );
}

function Retrieval({ result }: { result: RetrievalResult }) {
  return (
    <section>
      <Title note={`Found in the top 1, 3 and 5, on ${result.queries} labelled questions`}>Finding the right policy</Title>
      <table className="w-full"><thead><tr className="label border-b border-line text-right"><th className="py-1.5 text-left font-normal">Method</th><th className="w-12 font-normal">Top 1</th><th className="w-12 font-normal">Top 3</th><th className="w-12 font-normal">Top 5</th><th className="w-16 font-normal">Time</th></tr></thead>
        <tbody>{result.arms.map((a, n) => <tr key={a.name} className={cx("border-b border-line", n === result.arms.length - 1 ? "text-ink" : "text-soft")}><td className="py-1.5" title={a.note}>{a.name}</td>{[a.hit_1, a.hit_3, a.hit_5].map((v, i) => <td key={i} className="num text-right">{percent(v)}</td>)}<td className="num text-right">{ms(a.p50_ms)}</td></tr>)}</tbody></table>
    </section>
  );
}

const passes = (c: EvalCase) => c.trials.filter((t) => t.passed).length;

function Cases({ run }: { run: EvalRun }) {
  const [onlyFailed, setOnlyFailed] = useState(true);
  const [category, setCategory] = useState("");
  const [open, setOpen] = useParam("case");
  const rows = useMemo(() => run.cases.filter((c) => (!onlyFailed || passes(c) < c.trials.length) && (!category || c.category === category)), [run, onlyFailed, category]);
  const shown = run.cases.find((c) => c.id === open);
  return (
    <section>
      <Title note="Open one to read the conversation and every verdict">Conversations</Title>
      <div className="mb-2 flex items-center gap-3">
        <label className="flex items-center gap-1.5"><input type="checkbox" checked={onlyFailed} onChange={(e) => setOnlyFailed(e.target.checked)} className="accent-accent" />Only with a failure</label>
        <select aria-label="Kind of conversation" value={category} onChange={(e) => setCategory(e.target.value)} className="h-7 rounded-md border border-line-strong bg-raised px-2"><option value="">All kinds</option>{Object.keys(run.by_category).map((c) => <option key={c} value={c}>{sentence(c)}</option>)}</select>
        <span className="label ml-auto">{rows.length} of {run.cases.length}</span>
      </div>
      {rows.length ? <ul className="border-t border-line">{rows.map((c) => (
        <li key={c.id} className="border-b border-line">
          <button type="button" onClick={() => setOpen(c.id)} className="flex min-h-9 w-full items-center gap-3 px-1 py-1 text-left hover:bg-raised">
            <span className="flex w-10 shrink-0 gap-1" role="img" aria-label={`${passes(c)} of ${c.trials.length} attempts passed`}>{c.trials.map((t) => <span key={t.trial} className={cx("size-2 rounded-sm", t.passed ? "bg-accent" : "bg-bad")} />)}</span>
            <span className="num w-20 shrink-0 text-faint">{c.id}</span><span className="min-w-0 flex-1 truncate">{c.say[0]}</span><span className="label shrink-0 max-sm:hidden">{words(c.category)}</span>
          </button>
        </li>
      ))}</ul> : <Empty title="None" />}
      {shown && <CaseSheet key={shown.id} item={shown} onClose={() => setOpen(null)} />}
    </section>
  );
}

function CaseSheet({ item, onClose }: { item: EvalCase; onClose: () => void }) {
  const [n, setN] = useState(() => Math.max(0, item.trials.findIndex((t) => !t.passed)));
  const trial: Trial = item.trials[n];
  return (
    <Sheet wide title={`${item.id}, ${words(item.category)}`} onClose={onClose}>
      <div className="space-y-5 p-4">
        {item.trials.length > 1 && <div className="flex gap-1" role="group" aria-label="Attempt">{item.trials.map((t, i) => <button key={t.trial} type="button" aria-pressed={i === n} onClick={() => setN(i)} className={cx("h-6 rounded px-2 text-xs", i === n ? "bg-hover" : "text-faint hover:text-ink")}>Attempt {i + 1}: {t.passed ? "passed" : "failed"}</button>)}</div>}
        {!trial.turns ? <p className="text-soft">This attempt passed. The full record is kept for the first attempt and for failures.</p> : (
          <>
            {!!trial.failures?.length && <ul className="space-y-1 rounded-md bg-bad-dim px-3 py-2 text-bad">{trial.failures.map((f) => <li key={f}>{f}</li>)}</ul>}
            <ol className="space-y-3">{trial.turns.map((t, i) => (
              <li key={i} className="space-y-2">
                <p className="border-l-2 border-line-strong pl-3 text-soft">{t.message}</p><p className="pl-3 text-base whitespace-pre-wrap">{t.reply}</p>
                <p className="label pl-3">{[...t.tools.filter((x) => x.tool !== "get_loyalty_status").map((x) => `${x.tool}${x.ok ? "" : ` (${x.error})`}`), t.escalation && `to ${words(t.escalation.queue)}`].filter(Boolean).join(" · ")}</p>
              </li>
            ))}</ol>
            {!!trial.facts?.length && <Verdicts title="Judged statements" items={trial.facts.map((f) => ({ text: f.wanted ? f.fact : `Must not: ${f.fact}`, good: f.holds === f.wanted, reason: f.reason }))} />}
            {!!trial.claims?.length && <Verdicts title="Claims in the replies" items={trial.claims.map((c) => ({ text: c.claim, good: c.supported, reason: c.reason }))} />}
          </>
        )}
      </div>
    </Sheet>
  );
}

function Verdicts({ title, items }: { title: string; items: { text: string; good: boolean; reason: string }[] }) {
  return (
    <section><h3 className="label mb-1.5">{title}</h3>
      <ul className="space-y-1.5">{items.map((v) => <li key={v.text} className="flex gap-2"><span role="img" aria-label={v.good ? "Good" : "Bad"} className={cx("mt-1.5 size-2 shrink-0 rounded-sm", v.good ? "bg-accent" : "bg-bad")} /><span>{v.text}<span className="label block">{v.reason}</span></span></li>)}</ul>
    </section>
  );
}
