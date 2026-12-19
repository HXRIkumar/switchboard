"use client";

import { useQuery } from "@tanstack/react-query";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { api } from "@/lib/api";
import { usd } from "@/lib/format";
import { cx } from "./ui";

const VIEWS = [
  { href: "/inbox", name: "Inbox" },
  { href: "/traces", name: "Traces" },
  { href: "/evals", name: "Evaluation" },
];

export function Shell({ children }: { children: React.ReactNode }) {
  const path = usePathname();
  const { data: health, isError } = useQuery({ queryKey: ["health"], queryFn: api.health, refetchInterval: 15_000 });
  const { data: stats } = useQuery({ queryKey: ["stats"], queryFn: api.stats, refetchInterval: 10_000 });
  return (
    <div className="flex h-dvh flex-col md:flex-row">
      <nav aria-label="Main" className="flex shrink-0 items-center gap-1 border-line bg-side px-3 py-2 max-md:border-b md:w-48 md:flex-col md:items-stretch md:border-r md:py-4">
        <p className="px-2 font-medium max-md:mr-2 md:mb-3">Switchboard</p>
        {VIEWS.map((view) => {
          const active = path.startsWith(view.href);
          return (
            <Link key={view.href} href={view.href} aria-current={active ? "page" : undefined} className={cx("flex h-8 items-center justify-between rounded-md px-2 transition-colors duration-150", active ? "bg-hover text-ink" : "text-soft hover:text-ink")}>
              {view.name}
              {view.href === "/inbox" && !!stats?.waiting_for_specialist && (
                <span className="num ml-2 text-wait" aria-label={`${stats.waiting_for_specialist} waiting for a specialist`}>
                  {stats.waiting_for_specialist}
                </span>
              )}
            </Link>
          );
        })}
        <dl className="label mt-auto space-y-1 px-2 max-md:hidden">
          {isError && <p className="text-bad">API not reachable</p>}
          {health && (
            <>
              <div className="flex justify-between">
                <dt>Model</dt>
                <dd className="num">{health.model}</dd>
              </div>
              <div className="flex justify-between">
                <dt>Spent</dt>
                <dd className="num">
                  {usd(health.spent_usd)} / ${health.budget_usd}
                </dd>
              </div>
            </>
          )}
        </dl>
      </nav>
      <main className="min-h-0 min-w-0 flex-1">{children}</main>
    </div>
  );
}
