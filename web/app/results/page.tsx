import type { Metadata } from "next";
import Link from "next/link";
import { Chart } from "../../components/Chart.tsx";
import { Kind } from "../../components/Kind.tsx";
import type { Chart as Data } from "../../lib/charts.ts";
import { readCharts } from "../../lib/results.ts";

export const metadata: Metadata = {
  title: "Results",
  description: "What Tillkeeper catches, what it misses, and what it costs.",
};

const PARTS: { title: string; says: string; charts: string[] }[] = [
  {
    title: "What it catches",
    says: "First on attacks that others made up, then on our own.",
    charts: ["benchmark", "benchmark-types", "parts", "simulated-types", "new-attacks", "learning"],
  },
  {
    title: "With real AI agents",
    says: "Open AI models shop with test money, while sellers try to trick them.",
    charts: ["live-market", "live-bank"],
  },
  {
    title: "What it saves",
    says: "Every stop costs something too: the time of a person, or work that is not done.",
    charts: ["caught-by-size", "net-saving"],
  },
  {
    title: "Forecasts and slow drains",
    says: "What an agent will spend, and thieves who take a little each day.",
    charts: ["forecast-error", "forecast-range", "slow-drain"],
  },
];

export default function Results() {
  const charts = readCharts();
  const find = (id: string): Data[] => charts.filter((one) => one.id === id);
  return (
    <>
      <section className="stage">
        <h1>Results</h1>
        <p className="lead">Everything we measured, and where Tillkeeper does badly.</p>
        <p className="note">
          Scripts in <Link href="/docs/benchmarks#run-it-yourself">the repository</Link> write every
          number here, and anybody can run them. No company publishes real, labelled theft from
          paying agents. So each chart says where its numbers come from:
        </p>
        <ul className="kinds">
          <li>
            <Kind of="benchmark" /> Attacks that others made up.
          </li>
          <li>
            <Kind of="simulated" /> Our own simulator.
          </li>
          <li>
            <Kind of="test-chain" /> Real AI models, made-up shops and made-up money.
          </li>
        </ul>
      </section>
      <div className="wide">
        {PARTS.map((part) => {
          const shown = part.charts.flatMap(find);
          return shown.length ? (
            <section className="stack" key={part.title}>
              <h2>{part.title}</h2>
              <p>{part.says}</p>
              {shown.map((data) => (
                <Chart key={data.id} data={data} />
              ))}
            </section>
          ) : null;
        })}
        <section className="stack">
          <h2>Skipping the check</h2>
          <p>
            Each change of the code runs a program that tries to pay without a valid pass: with
            none, a made-up one, a changed one, for another payee, for more money, and with the same
            pass 100 times at once. None of them has ever got through.{" "}
            <Link href="/docs/live-agents#skipping-the-check">How we try</Link>
          </p>
        </section>
        <section className="stack">
          <h2>Speed</h2>
          <p>
            The goal is 500 checks each second on 4 processor cores, with 99 of 100 answers in less
            than 50 milliseconds. We are not there yet.{" "}
            <Link href="/docs/service#how-fast-it-is">The numbers</Link>
          </p>
        </section>
      </div>
    </>
  );
}
