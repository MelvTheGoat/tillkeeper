import type { Asked, Decision } from "../lib/api.ts";
import { plain, shortAddress } from "../lib/format.ts";

/** What an agent wants to pay for. All of it is somebody else's text, so we show it plainly. */
export function Payment({
  agent,
  asked,
  decision,
}: {
  agent: string;
  asked: Asked;
  decision: Decision;
}) {
  return (
    <dl className="asked">
      <dt>Agent</dt>
      <dd>{agent}</dd>
      <dt>Amount</dt>
      <dd>
        <b>{decision.amount_shown}</b>
      </dd>
      {asked.task && (
        <>
          <dt>Task</dt>
          <dd>{plain(asked.task)}</dd>
        </>
      )}
      <dt>Pay to</dt>
      <dd>
        {asked.payee_name && <>{plain(asked.payee_name)} </>}
        <code title={asked.payee}>{shortAddress(plain(asked.payee ?? ""))}</code>
      </dd>
      {asked.resource && (
        <>
          <dt>For</dt>
          <dd>
            <code>{plain(asked.resource)}</code>
          </dd>
        </>
      )}
    </dl>
  );
}
