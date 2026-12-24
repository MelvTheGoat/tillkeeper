import type { Metadata } from "next";
import { Answer } from "../../../components/Answer.tsx";
import { Form } from "../../../components/Form.tsx";
import { Payment } from "../../../components/Payment.tsx";
import { Refresh } from "../../../components/Refresh.tsx";
import { Scroll } from "../../../components/Scroll.tsx";
import type { Held, PastDecision, Review } from "../../../lib/api.ts";
import { moment, plain, shortAddress } from "../../../lib/format.ts";
import { ask } from "../../../lib/keeper.ts";
import { answerHold, lookBack } from "../actions.ts";

export const metadata: Metadata = { title: "Approvals" };

const MONEY = { held: "set aside", spent: "paid", released: "not paid in the end" } as const;

export default async function Approvals() {
  const [held, reviews, newest] = await Promise.all([
    ask<Held[]>("/v1/holds"),
    ask<Review[]>("/v1/reviews"),
    ask<PastDecision[]>("/v1/decisions?limit=25"),
  ]);
  return (
    <>
      <Refresh seconds={5} />
      <section className="stack">
        <h1>Approvals</h1>
        {held.length === 0 && (
          <p className="lead">Nothing waits for you. Payments that need your answer appear here.</p>
        )}
        {held.map((one) => (
          <Question key={one.question_id} held={one} />
        ))}
      </section>
      {reviews.length > 0 && (
        <section className="stack">
          <h2>Were these fine?</h2>
          <p>
            We picked these paid payments by chance. Your answers show us what we should have
            stopped.
          </p>
          {reviews.map(({ decision, agent, request }) => (
            <article className="chart" key={decision.decision_id}>
              <Payment agent={agent} asked={request} decision={decision} />
              <Form action={lookBack}>
                <input type="hidden" name="decision_id" value={decision.decision_id} />
                <YesNo yes="Yes, it was fine" no="No, it was bad" />
              </Form>
            </article>
          ))}
        </section>
      )}
      <section className="stack">
        <h2>Newest payments</h2>
        {newest.length === 0 ? <p>Your agents have not asked for a payment yet.</p> : null}
        <Scroll>
          <table>
            <thead>
              <tr>
                <th scope="col">When</th>
                <th scope="col">Agent</th>
                <th scope="col">Amount</th>
                <th scope="col">Pay to</th>
                <th scope="col">Answer</th>
                <th scope="col">Why</th>
              </tr>
            </thead>
            <tbody>
              {newest.map(({ decision, agent, request, money }) => (
                <tr key={decision.decision_id}>
                  <td className="tight">{moment(decision.decided_at)}</td>
                  <td className="tight">{agent}</td>
                  <td className="tight">{decision.amount_shown}</td>
                  <td>{plain(request.payee_name ?? shortAddress(request.payee ?? ""))}</td>
                  <td className="tight">
                    <Answer says={decision.decision} />
                    {money && <div className="small soft">{MONEY[money]}</div>}
                  </td>
                  <td className="roomy">{decision.reasons[0]?.text}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </section>
    </>
  );
}

function Question({ held }: { held: Held }) {
  const { decision, waiting } = held;
  return (
    <article className="chart">
      <Payment agent={held.agent} asked={held.request} decision={decision} />
      <div>
        <Answer says="hold" />
        <ul className="reasons">
          {decision.reasons.map(({ text }) => (
            <li key={text}>{text}</li>
          ))}
        </ul>
        {waiting > 1 && <p>{waiting} payments wait for this one answer.</p>}
      </div>
      <Form action={answerHold}>
        <input type="hidden" name="decision_id" value={decision.decision_id} />
        <YesNo yes="Approve" no="Refuse" />
        <p className="small soft">
          <b>If you approve:</b> {held.if_yes}
          <br />
          <b>If you refuse:</b> {held.if_no}
          <br />
          <b>If you do not answer</b> until {moment(held.answer_by)}: nothing is paid.
        </p>
      </Form>
    </article>
  );
}

function YesNo({ yes, no }: { yes: string; no: string }) {
  return (
    <div className="buttons">
      <button type="submit" name="answer" value="yes" className="button">
        {yes}
      </button>
      <button type="submit" name="answer" value="no" className="button quiet">
        {no}
      </button>
    </div>
  );
}
