import { readFileSync } from "node:fs";
import { join } from "node:path";
import type { Chart } from "./charts.ts";
import { curly } from "./format.ts";
import type { Example } from "./home.ts";
import type { Report } from "./own.ts";
import type { SimulatedAttack, Story } from "./runs.ts";

/** The results are one folder up. A script writes them, and we only read them. */
const RESULTS = join(process.cwd(), "..", "results");

export function readCharts(): Chart[] {
  const text = readFileSync(join(RESULTS, "charts.json"), "utf8");
  return JSON.parse(text, (_, value) => (typeof value === "string" ? curly(value) : value));
}

export function chart(charts: Chart[], id: string): Chart {
  const found = charts.find((one) => one.id === id);
  if (!found) throw new Error(`results/charts.json has no chart called ${id}`);
  return found;
}

/** Saved runs of a real AI model in the demo market. */
export function readStories(): Story[] {
  return JSON.parse(readFileSync(join(RESULTS, "live_runs.json"), "utf8"));
}

/** Attacks from the simulator, picked by chance. */
export function readAttacks(): SimulatedAttack[] {
  return JSON.parse(readFileSync(join(RESULTS, "attack_runs.json"), "utf8"));
}

/** One allowed, one held and one blocked payment of a sandbox. */
export function readExamples(): Example[] {
  return JSON.parse(readFileSync(join(RESULTS, "example_answers.json"), "utf8"));
}

/** What `tillkeeper replay` says about the payments in examples/payments.csv. */
export function readExampleReport(): Report {
  return JSON.parse(readFileSync(join(RESULTS, "example_report.json"), "utf8"));
}
