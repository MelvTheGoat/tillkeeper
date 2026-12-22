"use client";

import { type ReactNode, useState } from "react";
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
import { Answer, type Verdict } from "./Answer.tsx";
import { Kind } from "./Kind.tsx";
import { Scroll } from "./Scroll.tsx";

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
      {found && "report" in found && <Shown report={found.report} example={file.example} />}
    </>
  );
}

const VERDICTS: Verdict[] = ["allow", "hold", "block"];
const day = (at: string) => at.slice(0, 10);
const number = (value: number) => value.toLocaleString("en-US");

function Shown({ report, example }: { report: Report; example: boolean }) {
  const { currency, work, money, range } = report;
  const cash = (amount: string) => `${amount} ${currency}`;
  return (
    <section className="chart">
      <header>
        <div>
          <h2>What Tillkeeper would have done</h2>
          <Kind of={example ? "simulated" : "own"} />
        </div>
        <p>
          {number(report.payments)} payments of {cash(report.total)}, by {number(report.agents)}{" "}
          {report.agents === 1 ? "agent" : "agents"} to {number(report.payees)} payees, from{" "}
          {day(report.first)} to {day(report.last)}.
          {report.learned_from > 0 &&
            ` The ${number(report.learned_from)} payments before that only set the limits: ${cash(report.per_payment ?? "")} for one payment and ${cash(report.per_day ?? "")} in 24 hours.`}
        </p>
      </header>
      <Numbers head={["Answer", "Payments", `Amount, ${currency}`]}>
        {VERDICTS.map((verdict) => (
          <tr key={verdict}>
            <td>
              <Answer says={verdict} />
            </td>
            <td>{number(report.answers[verdict].payments)}</td>
            <td>{report.answers[verdict].amount}</td>
          </tr>
        ))}
      </Numbers>
      <h3>The money</h3>
      {money && (
        <Numbers head={["", currency]}>
          <Line name={`${number(money.bad.payments)} bad payments in the file`}>
            {money.bad.amount}
          </Line>
          <Line name="Bad money that would not have left">{money.kept}</Line>
          <Line name="Cost of the questions">{money.questions_cost}</Line>
          <Line name="Cost of stopping good payments">{money.stops_cost}</Line>
          <Line name="In all">{money.result}</Line>
        </Numbers>
      )}
      {range && (
        <p>
          Your file does not say which payments were bad, so there is only a range. If all stopped
          payments were bad, {cash(range.if_all_were_bad)} would not have left. If all were fine,
          stopping them would have cost {cash(range.if_all_were_fine)}.
        </p>
      )}
      <h3>The work</h3>
      <p>
        {number(work.questions)} questions to a person, {work.questions_a_week} a week. That is
        about {number(work.minutes)} minutes in all.
      </p>
      {report.reasons.length > 0 && (
        <>
          <h3>Why payments would have been stopped</h3>
          <Numbers head={["First reason", "Payments", `Amount, ${currency}`]}>
            {report.reasons.map((reason) => (
              <tr key={reason.code}>
                <td>{reason.text}</td>
                <td>{number(reason.payments)}</td>
                <td>{reason.amount}</td>
              </tr>
            ))}
          </Numbers>
          <h3>Where the most money was stopped</h3>
          <p>
            One row for each agent, payee and day. The answer is for the largest payment of them.
          </p>
          <Scroll>
            <table>
              <thead>
                <tr>
                  {[
                    "Row",
                    "Day",
                    "Agent",
                    "Payee",
                    "Payments",
                    `Amount, ${currency}`,
                    "Answer",
                    "Why",
                  ].map((name) => (
                    <th key={name}>{name}</th>
                  ))}
                </tr>
              </thead>
              <tbody>
                {report.examples.map((one) => (
                  <tr key={one.row}>
                    <td>{one.row}</td>
                    <td className="tight">{day(one.at)}</td>
                    <td>{one.agent}</td>
                    <td>{one.payee}</td>
                    <td>{number(one.payments)}</td>
                    <td className="tight">{one.amount}</td>
                    <td>
                      <Answer says={one.decision} />
                      {one.bad && " (it was bad)"}
                    </td>
                    <td className="roomy">{one.reason}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </Scroll>
        </>
      )}
      {report.skipped > 0 && (
        <details open>
          <summary>{number(report.skipped)} rows could not be read</summary>
          <ul>
            {report.problems.map((problem) => (
              <li key={problem}>{problem}</li>
            ))}
          </ul>
        </details>
      )}
      <p className="weak">
        The past cannot show everything. An agent that is stopped may do something else. And a file
        rarely says what the agent was told, which is where many attacks can be seen.
      </p>
      <details>
        <summary>What we assume</summary>
        <ul>
          {report.assumptions.map((text) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
      </details>
    </section>
  );
}

function Numbers({ head, children }: { head: string[]; children: ReactNode }) {
  return (
    <Scroll>
      <table className="numbers">
        <thead>
          <tr>{head.map((name) => (name ? <th key={name}>{name}</th> : <td key="none" />))}</tr>
        </thead>
        <tbody>{children}</tbody>
      </table>
    </Scroll>
  );
}

function Line({ name, children }: { name: string; children: ReactNode }) {
  return (
    <tr>
      <td>{name}</td>
      <td>{children}</td>
    </tr>
  );
}
