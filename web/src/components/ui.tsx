"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname, useRouter, useSearchParams } from "next/navigation";
import { useCallback, useEffect, useRef } from "react";
import { api } from "@/lib/api";
import { words } from "@/lib/format";

export const cx = (...parts: (string | false | null | undefined)[]) => parts.filter(Boolean).join(" ");

const TONES = {
  accent: "bg-accent-dim text-accent",
  wait: "bg-wait-dim text-wait",
  bad: "bg-bad-dim text-bad",
  info: "bg-info-dim text-info",
  plain: "bg-hover text-soft",
};
export type Tone = keyof typeof TONES;

export const OUTCOME_TONE: Record<string, Tone> = {
  answered: "plain",
  action_taken: "accent",
  asked_customer: "info",
  abstained: "info",
  escalated: "wait",
  refused: "bad",
};

export function Tag({ tone = "plain", children }: { tone?: Tone; children: React.ReactNode }) {
  return <span className={cx("inline-flex h-5 items-center rounded px-1.5 text-xs whitespace-nowrap", TONES[tone])}>{children}</span>;
}

const DOTS = { accent: "bg-accent", wait: "bg-wait", bad: "bg-bad", info: "bg-info", plain: "bg-faint" };
export function Dot({ tone, live, label }: { tone: Tone; live?: boolean; label?: string }) {
  return <span role={label ? "img" : undefined} aria-label={label} className={cx("inline-block size-1.5 shrink-0 rounded-full", DOTS[tone], live && "animate-[pulse-soft_1.4s_ease-in-out_infinite]")} />;
}

export function Button({ kind = "plain", className, ...props }: React.ButtonHTMLAttributes<HTMLButtonElement> & { kind?: "plain" | "primary" | "quiet" }) {
  const styles = {
    plain: "border border-line-strong hover:bg-hover",
    primary: "bg-accent font-medium text-side hover:opacity-90",
    quiet: "text-soft hover:bg-hover hover:text-ink",
  }[kind];
  return <button type="button" {...props} className={cx("inline-flex h-7 items-center justify-center gap-1.5 rounded-md px-2.5 text-sm transition-opacity duration-150 disabled:opacity-40", styles, className)} />;
}

export function Section({ title, aside, children }: { title: string; aside?: React.ReactNode; children: React.ReactNode }) {
  return (
    <section className="border-b border-line px-4 py-3 last:border-0">
      <div className="mb-2 flex items-center justify-between">
        <h2 className="label">{title}</h2>
        {aside}
      </div>
      {children}
    </section>
  );
}

export function Pair({ label, children }: { label: string; children: React.ReactNode }) {
  return (
    <div className="flex items-baseline justify-between gap-4 py-0.5">
      <dt className="shrink-0 text-soft">{label}</dt>
      <dd className="min-w-0 text-right break-words">{children}</dd>
    </div>
  );
}

export function Empty({ title, children }: { title: string; children?: React.ReactNode }) {
  return (
    <div className="flex h-full min-h-40 flex-col items-center justify-center gap-1 p-8 text-center">
      <p className="text-ink">{title}</p>
      {children && <div className="max-w-sm text-soft">{children}</div>}
    </div>
  );
}

export function Failed({ error }: { error: Error }) {
  return <Empty title="This could not be loaded">{error.message}</Empty>;
}

export function Loading({ rows = 6 }: { rows?: number }) {
  return (
    <div aria-busy="true" aria-label="Loading" className="space-y-2 p-4">
      {Array.from({ length: rows }, (_, n) => (
        <div key={n} className="h-8 animate-pulse rounded bg-raised" style={{ opacity: 1 - n / (rows + 1) }} />
      ))}
    </div>
  );
}

/** Keep a piece of state in the URL, so any view can be linked to. */
export function useParam(name: string): [string | null, (value: string | null) => void] {
  const params = useSearchParams();
  const router = useRouter();
  const path = usePathname();
  const set = useCallback(
    (value: string | null) => {
      const next = new URLSearchParams(params);
      if (value === null) next.delete(name);
      else next.set(name, value);
      router.replace(`${path}?${next}`, { scroll: false });
    },
    [name, params, path, router],
  );
  return [params.get(name), set];
}

/** A dialog for things worth reading in place. Escape and a click outside close it. */
export function Sheet({ title, onClose, wide, children }: { title: string; onClose: () => void; wide?: boolean; children: React.ReactNode }) {
  const ref = useRef<HTMLDialogElement>(null);
  useEffect(() => {
    const dialog = ref.current;
    if (dialog && !dialog.open) dialog.showModal();
  }, []);
  return (
    <dialog
      ref={ref}
      onClose={onClose}
      onClick={(e) => e.target === ref.current && ref.current?.close()}
      className={cx("m-auto max-h-[85vh] w-[calc(100vw-32px)] rounded-lg border border-line-strong bg-raised p-0 text-ink backdrop:bg-black/60", wide ? "max-w-3xl" : "max-w-lg")}
    >
      <header className="sticky top-0 flex items-center justify-between gap-4 border-b border-line bg-raised px-4 py-2.5">
        <h2 className="font-medium">{title}</h2>
        <Button kind="quiet" onClick={() => ref.current?.close()}>
          Close
        </Button>
      </header>
      {children}
    </dialog>
  );
}

export function Passage({ id, onClose }: { id: string; onClose: () => void }) {
  const { data, error } = useQuery({ queryKey: ["passage", id], queryFn: () => api.passage(id), staleTime: Infinity });
  return (
    <Sheet title={data ? `${data.title}: ${data.section}` : "Policy"} onClose={onClose}>
      <div className="px-4 py-3 text-base whitespace-pre-wrap">{error ? error.message : (data?.text ?? "Loading")}</div>
      {data && <p className="label border-t border-line px-4 py-2">Last updated {data.last_updated}</p>}
    </Sheet>
  );
}

export const passageName = (id: string) => words(id.split("#")[1]?.replaceAll("-", " ") ?? id);

export function TraceLink({ runId, children = "How this was answered" }: { runId: string; children?: React.ReactNode }) {
  return (
    <Link href={`/traces?run=${runId}`} className="label underline-offset-2 hover:text-ink hover:underline">
      {children}
    </Link>
  );
}
