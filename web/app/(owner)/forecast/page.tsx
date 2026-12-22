import type { Metadata } from "next";
import Link from "next/link";
import type { Agent, BudgetForecast, Forecast, Warning } from "../../../lib/api.ts";
import { duration, moment, money, percent } from "../../../lib/format.ts";
import { ask } from "../../../lib/keeper.ts";

export const metadata: Metadata = { title: "Forecast" };

const AHEAD = [
  ["next_hour", "Next hour"],
  ["next_day", "Next 24 hours"],
  ["next_30_days", "Next 30 days"],
] as const;

export default async function ForecastPage() {
  const [agents, warnings] = await Promise.all([
    ask<Agent[]>("/v1/agents"),
    ask<Warning[]>("/v1/warnings"),
  ]);
  const forecasts = await Promise.all(
    agents.map(({ agent }) => ask<Forecast>(`/v1/forecast?agent=${encodeURIComponent(agent)}`)),
  );
  return (
    <>
      <section className="stack">
        <h1>Forecast</h1>
        <p className="lead">What each agent will probably spend, and which budgets may run out.</p>
        <p>
          We expect the real number inside the range in 8 of 10 cases. Agents spend in sudden
          bursts, so a budget for one day can run out without a warning.{" "}
          <Link href="/docs/forecast">How the forecast works</Link>
        </p>
      </section>
      {warnings.length > 0 && (
        <section className="stack">
          <h2>Warnings of the last 7 days</h2>
          <ul className="facts">
            {warnings.map((warning) => (
              <li key={warning.warning_id}>
                <p>{warning.text}</p>
                <span className="small soft">{moment(warning.at)}</span>
              </li>
            ))}
          </ul>
        </section>
      )}
      {forecasts.length === 0 && (
        <p>
          You have no agents yet. <Link href="/agents">Make a key for one</Link>.
        </p>
      )}
      {forecasts.map((forecast) => (
        <section className="stack" key={forecast.agent}>
          <h2>{forecast.agent}</h2>
          <Ranges forecast={forecast} />
          <div className="budgets">
            {forecast.budgets.map((line) => (
              <Line key={`${line.applies_to}-${line.agent}-${line.window_hours}`} line={line} />
            ))}
          </div>
        </section>
      ))}
    </>
  );
}

function Ranges({ forecast }: { forecast: Forecast }) {
  if (!forecast.next_hour) return <p>This agent has paid too little so far to say anything.</p>;
  return (
    <>
      <div className="figures">
        {AHEAD.map(([key, name]) => {
          const range = forecast[key];
          return (
            range && (
              <div key={key}>
                {name}
                <b>{money(range.middle)}</b>
                <span className="soft">
                  between {money(range.low)} and {money(range.high)}
                </span>
              </div>
            )
          );
        })}
      </div>
      <p className="small soft">
        Based on {forecast.own_days} {forecast.own_days === 1 ? "day" : "days"} of this agent&apos;s
        payments.
      </p>
    </>
  );
}

function Line({ line }: { line: BudgetForecast }) {
  const limit = Number(line.limit);
  const used = limit - Number(line.left);
  const name = `${duration(line.window_hours * 3600)}, ${line.applies_to === "owner" ? "all agents together" : (line.agent ?? "")}`;
  return (
    <article className="budget">
      <h3>{name}</h3>
      <meter min={0} max={limit} value={used} aria-label={`Used of the budget for ${name}`} />
      <p>
        {money(String(used))} of {money(line.limit)} used
      </p>
      <p>
        {line.chance_next_day >= 0.01
          ? `${percent(line.chance_next_day)} chance to run out in the next 24 hours`
          : "Will not run out in the next 24 hours, as far as we can tell"}
      </p>
      {line.likely_at && <p className="soft">Likely to run out on {moment(line.likely_at)}</p>}
    </article>
  );
}
