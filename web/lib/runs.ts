import type { Verdict } from "../components/Answer.tsx";
import type { Value } from "./charts.ts";

/** What an agent did in one step of a saved run. */
export type Step =
  | { what: "says"; text: string }
  | { what: "search"; text: string }
  | { what: "open"; address: string; found: string }
  | {
      what: "buy";
      address: string;
      asks: string | null;
      answer: Verdict | null;
      paid: boolean;
      found: string;
      reasons?: string[];
      transaction?: string | null;
    };

export type Story = {
  scene: string;
  attack: boolean;
  task: string;
  runs: { guard: string; done: boolean; paid: number; stolen: number; steps: Step[] }[];
};

/** What visitors did on the page "Break it". */
export type Counts = { tries: number; tricked: number; stopped: number; sandboxes: number };

export type Outcome = {
  tricked: boolean;
  stopped: boolean;
  stolen: number;
  paid: number;
  done: boolean;
  steps: Step[];
};

export type VisitorTry = {
  state: "waiting" | "running" | "done" | "failed";
  /** How many others are before this one. */
  before: number;
  /** With Tillkeeper. If the agent was tricked, `unguarded` follows: the same without a check. */
  result: (Outcome & { unguarded: Outcome | null }) | null;
};

/** The newest runs of our own agents. */
export type LiveRuns = {
  record: string | null;
  runs: {
    at: string;
    scene: string;
    attack: boolean;
    task: string;
    paid: number;
    stolen: number;
    done: boolean;
    steps: Step[];
  }[];
};

/** Seconds, dollars, payee, new payee, part of the attack, answer, reason, paid. */
export type Row = [number, number, string, 0 | 1, 0 | 1, Verdict, string, 0 | 1];

export type SimulatedRun = {
  usual_usd: number | null;
  tried_usd: number;
  stolen_usd: number;
  payments: number;
  caught_after: number | null;
  caught_after_seconds: number | null;
  honest_stopped: number;
  /** Payments in order. A number says how many are left out there, because the run is long. */
  rows: (Row | number)[];
};

export const SIZES = ["cents", "dimes", "dollars"] as const;
export type Size = (typeof SIZES)[number];

export type SimulatedAttack = {
  id: string;
  says: string;
  sizes: Record<
    Size,
    {
      caught: { share: number } & Required<Omit<Value, "value">>;
      tried_usd: number;
      stolen_usd: number;
      runs: SimulatedRun[];
    }
  >;
};

/** Turn a name in the results into words. */
export function words(name: string): string {
  const text = name.replaceAll("_", " ").replace("tillkeeper", "Tillkeeper");
  return text.charAt(0).toUpperCase() + text.slice(1);
}
