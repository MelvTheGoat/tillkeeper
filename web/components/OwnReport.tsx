"use client";

import { useState } from "react";
import {
  CannotRead,
  type Choice,
  FIELDS,
  type Field,
  guess,
  guessBad,
  hide,
  MOST_BYTES,
  NEEDED,
  type Report,
  readTable,
  type Table,
  valuesOf,
  withNames,
} from "../lib/own.ts";
import { ReportView } from "./ReportView.tsx";

const CURRENCIES = ["USD", "EUR", "GBP", "USDC", "AUD", "CAD", "CHF", "INR", "JPY", "SEK"];
const EXAMPLE = "/example-payments.csv";

type File_ = { name: string; table: Table; example: boolean };

/** Read a file, ask which column holds what, and show the report. */
export function OwnReport() {
  const [file, setFile] = useState<File_ | null>(null);
  const [problem, setProblem] = useState("");
  const open = async (name: string, load: () => Promise<string>, example = false) => {
    setFile(null);
    try {
      const table = readTable(await load(), name);
      setFile({ name, table, example });
      setProblem("");
    } catch (error) {
      if (!(error instanceof CannotRead)) throw error;
      setProblem(error.message);
    }
  };
  return (
    <>
      <section className="stack">
        <h2>1. Choose a file</h2>
        <label className="field">
          CSV or JSON lines, with one payment in each row
          <input
            type="file"
            accept=".csv,.jsonl,.ndjson"
            onChange={(event) => {
              const chosen = event.target.files?.[0];
              if (!chosen) return;
              open(chosen.name, async () => {
                if (chosen.size > MOST_BYTES) throw new CannotRead("This file is too large.");
                return chosen.text();
              });
            }}
          />
        </label>
        <p>
          No file at hand?{" "}
          <button
            type="button"
            className="link"
            onClick={() => open(EXAMPLE, async () => (await fetch(EXAMPLE)).text(), true)}
          >
            Use our example
          </button>
          , which comes from our simulator.
        </p>
        <p aria-live="polite" className={problem ? "said problem" : ""}>
          {problem}
        </p>
      </section>
      {file && <Columns key={file.name + file.table.rows.length} file={file} />}
    </>
  );
}

function Columns({ file }: { file: File_ }) {
  const { table } = file;
  const [choice, setChoice] = useState<Choice>(() => guess(table.columns));
  const [currency, setCurrency] = useState("USD");
  const [smallest, setSmallest] = useState(false);
  const values = choice.bad ? valuesOf(table, choice.bad) : [];
  const [bad, setBad] = useState(() => guessBad(values));
  const [state, setState] = useState<"idle" | "busy">("idle");
  const [found, setFound] = useState<{ report: Report } | { problem: string } | null>(null);

  const choose = (field: Field, column: string) => {
    setChoice({ ...choice, [field]: column });
    if (field === "bad") setBad(guessBad(valuesOf(table, column)));
  };
  const send = async () => {
    setState("busy");
    setFound(null);
    try {
      const { rows, names } = await hide(table, choice, { currency, bad });
      const reply = await fetch("/api/reports", {
        method: "POST",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ rows, smallest }),
      });
      const data = await reply.json();
      if (reply.ok) setFound({ report: withNames(data, names) });
      else setFound({ problem: data.message });
    } catch {
      setFound({ problem: "We got no answer. Please try again." });
    }
    setState("idle");
  };

  const ready = NEEDED.every((field) => choice[field]);
  return (
    <>
      <section className="stack">
        <h2>2. Which column holds what?</h2>
        <p>
          We guessed from the names in {file.example ? "our example" : file.name}. Please check it.
        </p>
        <form
          onSubmit={(event) => {
            event.preventDefault();
            send();
          }}
        >
          <fieldset className="plain" disabled={state === "busy"}>
            <div className="columns">
              {(Object.keys(FIELDS) as Field[]).map((field) => (
                <label key={field}>
                  {FIELDS[field]}
                  <select
                    value={choice[field]}
                    required={NEEDED.includes(field)}
                    onChange={(event) => choose(field, event.target.value)}
                  >
                    <option value="">
                      {NEEDED.includes(field) ? "Choose a column" : "Not in the file"}
                    </option>
                    {table.columns.map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                </label>
              ))}
              {!choice.currency && (
                <label>
                  Currency of all payments
                  <select value={currency} onChange={(event) => setCurrency(event.target.value)}>
                    {CURRENCIES.map((name) => (
                      <option key={name}>{name}</option>
                    ))}
                  </select>
                </label>
              )}
              {choice.bad && values.length > 0 && (
                <label>
                  The word for a bad payment
                  <select value={bad} onChange={(event) => setBad(event.target.value)}>
                    {values.map((value) => (
                      <option key={value}>{value}</option>
                    ))}
                  </select>
                </label>
              )}
            </div>
            <div className="choice">
              <label>
                <input
                  type="checkbox"
                  checked={smallest}
                  onChange={(event) => setSmallest(event.target.checked)}
                />
                Amounts are in the smallest unit: 1250 means 12.50
              </label>
            </div>
            <button type="submit" className="button" disabled={!ready}>
              {state === "busy" ? "Working on it" : "Write the report"}
            </button>
          </fieldset>
        </form>
      </section>
      <div aria-live="polite">
        {state === "busy" && <p className="said">This can take half a minute.</p>}
        {found && "problem" in found && <p className="said problem">{found.problem}</p>}
      </div>
      {found && "report" in found && <ReportView report={found.report} example={file.example} />}
    </>
  );
}
