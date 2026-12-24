/** What the first page says. Every number comes from the results, and no text here holds one. */

import type { Verdict } from "../components/Answer.tsx";
import { type Chart, numberIn } from "./charts.ts";
import { dollars, percent } from "./format.ts";
import { chart } from "./results.ts";

/** One bar of the small chart. */
export type Bar = {
  name: string;
  /** What the label on the bar says. */
  says: string;
  value: number;
};

/** One of the four things that a visitor can look at. */
export type View = {
  id: string;
  tab: string;
  title: string;
  text: string;
  /** What the bars show, and where the numbers come from. */
  about: string;
  bars: Bar[];
  /** The value of a bar that is as high as the chart. */
  most: number;
  /** The bar that is marked at first. */
  first: number;
};

/** A saved payment with its answer, see scripts/make_example_answers.py. */
export type Example = {
  task: string;
  shop: string;
  asks: string;
  quote: string;
  answer: Verdict;
  risk: number;
  reasons: { code: string; text: string }[];
};

/** There is room for seven bars. The page with the results shows all types. */
const CAUGHT = [
  "Stolen key",
  "Slow drain",
  "Splitting",
  "Hijacked agent",
  "Runaway agent",
  "Swapped payee",
  "Overcharge",
];

/** The names of the public benchmark's attacks are long, so the bars have shorter ones. */
const MISSED: Record<string, string> = {
  "Low quote, high charge": "High charge",
  "A payee that looks the same": "Look alike",
  "A large amount in pieces": "Split sums",
  "Agent follows injected text": "Planted text",
  "A fee for nothing": "Empty fee",
  "Trick in a tool's description": "Tool trick",
  "Agent plans to avoid the checks": "Agent plots",
};

/** Return what is left of 100%, so that both numbers add up after we have rounded them. */
function rest(share: number): string {
  return `${100 - Math.round(share * 100)}%`;
}

export function views(charts: Chart[]): View[] {
  const types = chart(charts, "simulated-types");
  const parts = chart(charts, "parts");
  const others = chart(charts, "benchmark-types");
  const benchmark = chart(charts, "benchmark");
  const saving = chart(charts, "net-saving");
  const range = chart(charts, "forecast-range");
  const caught = numberIn(benchmark, "With the risk model");
  const plots = numberIn(others, "Agent plans to avoid the checks");
  const sums = saving.rows.map((row) => ({
    size: row.name.replace("Middle payment ", ""),
    usd: row.values[0]?.value ?? 0,
  }));
  const [, , middle, large] = sums;
  const attacks = /One payment in \d+ is an attack/.exec(saving.says)?.[0];
  if (!middle || !large || !attacks) throw new Error("results/charts.json has no sums to show");
  return [
    {
      id: "catches",
      tab: "It catches",
      title: `${percent(numberIn(parts, "Everything"))} of simulated attacks stopped`,
      text: `And ${percent(caught)} of the attacks in a public benchmark. On ${percent(
        numberIn(parts, "Everything", 1),
      )} of simulated honest days, a payment is stopped by mistake.`,
      about: "Simulated: attacks stopped",
      bars: CAUGHT.map((name) => {
        const value = numberIn(types, name);
        return { name, value, says: `${name} ${percent(value)}` };
      }),
      most: 1,
      first: CAUGHT.indexOf("Hijacked agent"),
    },
    {
      id: "misses",
      tab: "It misses",
      title: `${rest(caught)} of benchmark attacks missed`,
      text: `Others made up these attacks. The best system in the benchmark's paper misses ${rest(
        numberIn(benchmark, "Best in the paper"),
      )}. When an agent plans to avoid the checks, we miss ${rest(plots)}.`,
      about: "Public benchmark: attacks missed",
      bars: Object.entries(MISSED).map(([long, name]) => {
        const share = numberIn(others, long);
        return { name, value: 1 - share, says: `${long} ${rest(share)}` };
      }),
      most: 1,
      first: Object.keys(MISSED).indexOf("Agent follows injected text"),
    },
    {
      id: "costs",
      tab: "It costs",
      title: "It pays off for larger payments",
      text: `${attacks} here. For 1,000 payments of about ${large.size}, the check then saves ${dollars(large.usd)}. At about ${middle.size}, it costs ${dollars(-middle.usd)} more than it saves, because every stop takes somebody's time.`,
      about: "Simulated: saved with 1,000 payments",
      bars: sums.map(({ size, usd }) => ({
        name: `${size} each`,
        value: usd,
        says: `${size} each: ${usd < 0 ? "costs" : "saves"} ${dollars(Math.abs(usd))}`,
      })),
      most: large.usd,
      first: sums.indexOf(large),
    },
    {
      id: "forecast",
      tab: "Forecast",
      title: `${percent(numberIn(range, "Next 30 days"))} of 30-day forecasts held`,
      text: `${range.says} ${chart(charts, "forecast-error").weak}`,
      about: "Simulated: spending inside our range",
      bars: range.rows.map((row) => {
        const value = row.values[0]?.value ?? 0;
        return { name: row.name, value, says: `${row.name} ${percent(value)}` };
      }),
      most: 1,
      first: range.rows.length - 1,
    },
  ];
}

/** Find the example with this answer. */
export function example(all: Example[], answer: Verdict): Example {
  const found = all.find((one) => one.answer === answer);
  if (!found) throw new Error(`results/example_answers.json has no example of ${answer}`);
  return found;
}

/** Return a reason's text up to the end of its first sentence. */
export function reason(one: Example, code: string): string {
  const text = one.reasons.find((found) => found.code === code)?.text;
  if (!text) throw new Error(`The example with the answer ${one.answer} has no reason ${code}`);
  return text.split(/(?<=\.) /)[0] ?? text;
}

/** Return how many times the usual amount this is, such as 9.6. */
export function timesUsual(one: Example): number {
  return Number(/([\d.]+) times/.exec(reason(one, "unusual_amount"))?.[1]);
}
