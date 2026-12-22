"use client";

import { dollars, moment } from "../lib/format.ts";
import { useNews } from "../lib/news.ts";
import { type LiveRuns, words } from "../lib/runs.ts";
import { Steps } from "./Steps.tsx";

/** What our own agents did just now. Nothing appears if this website has no demo agents. */
export function LiveFeed() {
  const live = useNews<LiveRuns>("/api/live", 20);
  if (!live || live.runs.length === 0) return null;
  return (
    <section className="stack">
      <h2>Just now</h2>
      <p>
        Now and then, one of our agents goes shopping. It never saw the shops before, and every
        payment is checked.
      </p>
      <div className="chart feed">
        {live.runs.map((run) => (
          <details key={run.at}>
            <summary>
              {moment(run.at)}. {words(run.scene)}: paid {dollars(run.paid)}
              {run.attack && <>, {run.stolen ? dollars(run.stolen) : "none"} of it stolen</>}
            </summary>
            <p className="soft">The task: {run.task}</p>
            <Steps steps={run.steps} record={live.record} />
          </details>
        ))}
      </div>
    </section>
  );
}
