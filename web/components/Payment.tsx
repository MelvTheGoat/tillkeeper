import { Fragment } from "react";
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
            <code>{breakable(plain(asked.resource))}</code>
          </dd>
        </>
      )}
    </dl>
  );
}

/** Let a long address break after a slash, not in the middle of a word. */
function breakable(address: string) {
  const parts = address.split(/(?<=\/)(?!\/)/);
  return parts.map((part, n) => (
    // biome-ignore lint/suspicious/noArrayIndexKey: the parts never move
    <Fragment key={n}>
      {part}
      <wbr />
    </Fragment>
  ));
}
