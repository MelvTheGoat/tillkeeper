import type { ReactNode } from "react";
import { day, grouped } from "../lib/format.ts";
import type { Report } from "../lib/own.ts";
import { Answer, type Verdict } from "./Answer.tsx";
import { Kind } from "./Kind.tsx";
import { Scroll } from "./Scroll.tsx";

const VERDICTS: Verdict[] = ["allow", "hold", "block"];
const number = (value: number) => value.toLocaleString("en-US");

type Props = { report: Report; example: boolean };

/** What Tillkeeper would have done with past payments. */
export function ReportView({ report, example }: Props) {
  const { currency, work, money, range } = report;
  const cash = (amount: string) => `${grouped(amount)}\u{a0}${currency}`;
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
      <div className="sides">
        <div className="stack">
          <h3>The answers</h3>
          <Numbers head={["Answer", "Payments", `Amount, ${currency}`]}>
            {VERDICTS.map((verdict) => (
              <tr key={verdict}>
                <td>
                  <Answer says={verdict} />
                </td>
                <td>{number(report.answers[verdict].payments)}</td>
                <td>{grouped(report.answers[verdict].amount)}</td>
              </tr>
            ))}
          </Numbers>
        </div>
        <div className="stack">
          <h3>The money</h3>
          {money && (
            <Numbers head={["", currency]}>
              <Line name={`${number(money.bad.payments)} bad payments in the file`}>
                {grouped(money.bad.amount)}
              </Line>
              <Line name="Bad money that would not have left">{grouped(money.kept)}</Line>
              <Line name="Cost of the questions">{grouped(money.questions_cost)}</Line>
              <Line name="Cost of stopping good payments">{grouped(money.stops_cost)}</Line>
              <Line name="In all">{grouped(money.result)}</Line>
            </Numbers>
          )}
          {range && (
            <p>
              Your file does not say which payments were bad, so there is only a range. If all
              stopped payments were bad, {cash(range.if_all_were_bad)} would not have left. If all
              were fine, stopping them would have cost {cash(range.if_all_were_fine)}.
            </p>
          )}
        </div>
      </div>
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
                <td>{grouped(reason.amount)}</td>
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
                    <td className="tight">{grouped(one.amount)}</td>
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
