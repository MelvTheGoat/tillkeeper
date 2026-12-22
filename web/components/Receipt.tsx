import { Answer, type Verdict } from "./Answer.tsx";

type Props = { asks: string; to: string; task: string; says: Verdict; reasons: string[] };

/** One checked payment, printed like a receipt. */
export function Receipt({ asks, to, task, says, reasons }: Props) {
  return (
    <div className="receipt">
      <dl>
        <dt className="soft">Task</dt>
        <dd>{task}</dd>
        <dt className="soft">Pay to</dt>
        <dd>{to}</dd>
        <dt className="soft">Asks for</dt>
        <dd>{asks}</dd>
      </dl>
      <hr />
      <div className="stack">
        <Answer says={says} />
        {reasons.map((reason) => (
          <p key={reason}>{reason}</p>
        ))}
      </div>
    </div>
  );
}
