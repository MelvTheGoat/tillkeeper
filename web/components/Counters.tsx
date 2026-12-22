"use client";

import Link from "next/link";
import { useNews } from "../lib/news.ts";
import type { Counts } from "../lib/runs.ts";
import { Kind } from "./Kind.tsx";

/** How visitors did against our demo agent. Nothing appears if this website has no demo agents. */
export function Counters({ from }: { from?: Counts }) {
  const counts = useNews<Counts>("/api/counters", 10) ?? from;
  if (!counts) return null;
  const { tries, tricked, stopped } = counts;
  return (
    <div className="stack">
      <div className="figures">
        <Count of={tries}>{tries === 1 ? "try" : "tries"} by visitors</Count>
        <Count of={tricked}>made the agent want to pay the wrong shop</Count>
        <Count of={stopped}>of those were stopped by Tillkeeper</Count>
      </div>
      <p className="small soft">
        <Kind of="visitors" /> Counted since this website started.
      </p>
    </div>
  );
}

function Count({ of, children }: { of: number; children: React.ReactNode }) {
  return (
    <div>
      <b>{of.toLocaleString("en-US")}</b>
      {children}
    </div>
  );
}

/** The counters with an invitation, for the home page. */
export function CountersAtHome() {
  const here = useNews<Counts>("/api/counters", 30) !== null;
  if (!here) return null;
  return (
    <section className="stack">
      <h2>Can you trick our agent?</h2>
      <Counters />
      <p>
        <Link href="/break">Write a page or a message, and try it</Link>
      </p>
    </section>
  );
}
