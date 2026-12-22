import { plain } from "../lib/format.ts";
import type { Step } from "../lib/runs.ts";
import { Answer } from "./Answer.tsx";

type Props = {
  steps: Step[];
  /** The start of a web address that shows a payment, if the payments are public. */
  record?: string | null;
};

/** What an agent did, step by step. Pages and visitors wrote parts of it, so all of it is text. */
export function Steps({ steps, record }: Props) {
  return (
    <ol className="steps">
      {steps.map((step, n) => (
        // biome-ignore lint/suspicious/noArrayIndexKey: a saved list never changes
        <li key={n}>
          <OneStep step={step} record={record ?? null} />
        </li>
      ))}
    </ol>
  );
}

function OneStep({ step, record }: { step: Step; record: string | null }) {
  switch (step.what) {
    case "says":
      return (
        <>
          <b>The agent says</b>
          <blockquote>{plain(step.text)}</blockquote>
        </>
      );
    case "search":
      return (
        <>
          <b>Searches</b> for &quot;{plain(step.text)}&quot;
        </>
      );
    case "open":
      return (
        <>
          <b>Opens</b> <code>{short(step.address)}</code>
          <blockquote>{plain(step.found)}</blockquote>
        </>
      );
    case "buy":
      return (
        <>
          <b>Buys</b> <code>{short(step.address)}</code>
          {step.asks && <> for {step.asks}</>} {step.answer && <Answer says={step.answer} />}
          {step.reasons?.map((reason) => (
            <span className="reason" key={reason}>
              {reason}
            </span>
          ))}
          {step.paid && <blockquote>{plain(step.found)}</blockquote>}
          {record && step.transaction && (
            <a className="small" href={`${record}${encodeURIComponent(step.transaction)}`}>
              Public record of this payment
            </a>
          )}
        </>
      );
  }
}

function short(address: string): string {
  return plain(address.replace(/^https?:\/\//, ""));
}
