/** Reads a visitor's own file in the browser, and hides who is in it before anything is sent. */

import type { Verdict } from "../components/Answer.tsx";

export type Table = { columns: string[]; rows: Record<string, string>[] };

export const FIELDS = {
  at: "When",
  payee: "Who got the money",
  amount: "Amount",
  currency: "Currency",
  agent: "Which agent paid",
  bad: "Was it fraud or a mistake?",
} as const;
export type Field = keyof typeof FIELDS;
export const NEEDED: Field[] = ["at", "payee", "amount"];

/** Which column holds what. Empty if the file has no such column. */
export type Choice = Record<Field, string>;

export const MOST_ROWS = 10_000;
export const MOST_BYTES = 5_000_000;

export class CannotRead extends Error {}

/** Read CSV or JSON lines. */
export function readTable(text: string, name: string): Table {
  const plain = text.replace(/^\uFEFF/, "");
  const table = /\.(jsonl|ndjson)$/i.test(name) ? fromLines(plain) : fromCsv(plain);
  if (!table.rows.length) throw new CannotRead("There are no payments in this file.");
  if (table.rows.length > MOST_ROWS) {
    throw new CannotRead(
      `This file has more than ${MOST_ROWS.toLocaleString("en-US")} payments. The command line tool has no such limit.`,
    );
  }
  return table;
}

function fromLines(text: string): Table {
  const columns = new Set<string>();
  const rows = text
    .split("\n")
    .filter((line) => line.trim())
    .map((line, at) => {
      let row: unknown;
      try {
        row = JSON.parse(line);
      } catch {
        row = null;
      }
      if (typeof row !== "object" || row === null || Array.isArray(row)) {
        throw new CannotRead(`Line ${at + 1} is not a JSON object.`);
      }
      const found = Object.entries(row).map(([name, value]) => {
        columns.add(name);
        return [name, value === null || typeof value === "object" ? "" : String(value)];
      });
      return Object.fromEntries(found);
    });
  return { columns: [...columns], rows };
}

function fromCsv(text: string): Table {
  const head = text.slice(0, text.search(/\r?\n|$/));
  const count = (mark: string) => head.split(mark).length;
  const mark = [",", ";", "\t"].sort((a, b) => count(b) - count(a))[0] as string;
  const [names, ...lines] = cells(text, mark);
  if (!names || names.length < 3) {
    throw new CannotRead("The first line must hold the names of at least three columns.");
  }
  if (new Set(names).size !== names.length) throw new CannotRead("Two columns have the same name.");
  const rows = lines.map((line) =>
    Object.fromEntries(names.map((name, at) => [name, line[at] ?? ""])),
  );
  return { columns: names, rows };
}

/** Split CSV into lines of cells. A cell in quotes can hold anything, also new lines. */
function cells(text: string, mark: string): string[][] {
  const lines: string[][] = [];
  let line: string[] = [];
  let cell = "";
  let quoted = false;
  const endLine = () => {
    line.push(cell);
    if (line.length > 1 || cell) lines.push(line);
    line = [];
    cell = "";
  };
  for (let at = 0; at < text.length; at++) {
    const sign = text[at] as string;
    if (quoted) {
      if (sign !== '"') cell += sign;
      else if (text[at + 1] === '"') cell += text[at++];
      else quoted = false;
    } else if (sign === '"' && !cell) quoted = true;
    else if (sign === mark) {
      line.push(cell);
      cell = "";
    } else if (sign === "\n") {
      if (cell.endsWith("\r")) cell = cell.slice(0, -1);
      endLine();
    } else cell += sign;
  }
  if (quoted) throw new CannotRead("A quote in this file never ends.");
  endLine();
  return lines;
}

const NAMES: Record<Field, RegExp> = {
  at: /^(at|date|time|timestamp|created|created_at|when)$|time|date/i,
  payee: /^(payee|payee_id|merchant|recipient|to|seller|vendor)$|payee|merchant|recipient/i,
  amount: /^amount$|amount|price|total/i,
  currency: /currency|asset/i,
  agent: /^agent$|agent|bot|card/i,
  bad: /^bad$|fraud|disputed|chargeback|label/i,
};

/** Guess which column holds what, from its name. A column is used once. */
export function guess(columns: string[]): Choice {
  const free = new Set(columns);
  const choice = {} as Choice;
  for (const field of Object.keys(FIELDS) as Field[]) {
    const found =
      columns.find((name) => free.has(name) && name.toLowerCase() === field) ??
      columns.find((name) => free.has(name) && NAMES[field].test(name)) ??
      "";
    free.delete(found);
    choice[field] = found;
  }
  return choice;
}

/** The values of a column, if there are few enough to choose from. */
export function valuesOf(table: Table, column: string): string[] {
  const values = new Set(table.rows.map((row) => row[column] ?? ""));
  return values.size > 50 ? [] : [...values].filter(Boolean).sort();
}

const GOOD_GUESS = /^(1|true|yes|y|bad|fraud|chargeback|disputed)$/i;

export function guessBad(values: string[]): string {
  return values.find((value) => GOOD_GUESS.test(value)) ?? values[0] ?? "";
}

type Sent = {
  at: string;
  payee: string;
  amount: string;
  currency?: string;
  agent?: string;
  bad?: "yes" | "no";
};
export type Hidden = { rows: Sent[]; names: Map<string, string> };

/**
 * Keep only the chosen columns, and give each payee and agent another name.
 *
 * The new names depend on a random key that never leaves this page. `names` turns them back.
 */
export async function hide(
  table: Table,
  choice: Choice,
  { currency, bad }: { currency: string; bad: string },
): Promise<Hidden> {
  const key = await crypto.subtle.generateKey({ name: "HMAC", hash: "SHA-256" }, false, ["sign"]);
  const names = new Map<string, string>();
  const known = new Map<string, string>();
  const other = async (name: string): Promise<string> => {
    const found = known.get(name);
    if (found || !name) return found ?? "";
    const code = await crypto.subtle.sign("HMAC", key, new TextEncoder().encode(name));
    const hex = Array.from(new Uint8Array(code), (one) => one.toString(16).padStart(2, "0"));
    const made = `id-${hex.join("").slice(0, 24)}`;
    known.set(name, made);
    names.set(made, name);
    return made;
  };
  const rows: Sent[] = [];
  for (const row of table.rows) {
    const value = (field: Field) => (choice[field] ? (row[choice[field]] ?? "").trim() : "");
    const agent = await other(value("agent"));
    rows.push({
      at: asTime(value("at")).slice(0, 200),
      payee: await other(value("payee")),
      amount: value("amount").slice(0, 200),
      currency: (choice.currency ? value("currency") : currency).slice(0, 200),
      ...(agent && { agent }),
      ...(choice.bad && { bad: value("bad") === bad ? ("yes" as const) : ("no" as const) }),
    });
  }
  return { rows, names };
}

/** Turn a number that counts from 1970 into a time. Everything else stays as it is. */
function asTime(text: string): string {
  if (/^\d{9,10}(\.\d+)?$/.test(text)) return new Date(Number(text) * 1000).toISOString();
  if (/^\d{12,13}$/.test(text)) return new Date(Number(text)).toISOString();
  return text;
}

type Count = { payments: number; amount: string };

/** The report, as `OwnReport` in src/tillkeeper/own_report.py writes it. */
export type Report = {
  payments: number;
  learned_from: number;
  repeated: number;
  skipped: number;
  problems: string[];
  first: string;
  last: string;
  agents: number;
  payees: number;
  currency: string;
  total: string;
  answers: Record<Verdict, Count>;
  reasons: { code: string; text: string; payments: number; amount: string }[];
  by_agent: { agent: string; all: Count; stopped: Count }[];
  work: { questions: number; minutes: number; questions_a_week: number };
  money: {
    bad: Count;
    kept: string;
    questions_cost: string;
    stops_cost: string;
    result: string;
  } | null;
  range: { if_all_were_bad: string; if_all_were_fine: string } | null;
  examples: {
    row: number;
    at: string;
    agent: string;
    payee: string;
    payments: number;
    amount: string;
    decision: Verdict;
    reason: string;
    bad: boolean | null;
  }[];
  per_payment: string | null;
  per_day: string | null;
  assumptions: string[];
};

/** Give everybody the name back that the file has. */
export function withNames(report: Report, names: Map<string, string>): Report {
  const name = (hidden: string) => names.get(hidden) ?? hidden;
  return {
    ...report,
    by_agent: report.by_agent.map((one) => ({ ...one, agent: name(one.agent) })),
    examples: report.examples.map((one) => ({
      ...one,
      agent: name(one.agent),
      payee: name(one.payee),
    })),
  };
}
