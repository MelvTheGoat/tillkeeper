"use client";

import { useEffect, useState } from "react";
import { dollars, duration, percent } from "../lib/format.ts";
import {
  type Row,
  SIZES,
  type SimulatedAttack,
  type SimulatedRun,
  type Size,
} from "../lib/runs.ts";
import { Answer } from "./Answer.tsx";

const NAMES: Record<Size, string> = {
  cents: "About 4 cents",
  dimes: "40 cents",
  dollars: "4 dollars",
};
/** A whole run plays in about this many seconds, however long the attack was. */
const LONGEST = 6;

export function AttackRuns({ attack }: { attack: SimulatedAttack }) {
  const [size, setSize] = useState<Size>("dimes");
  const [number, setNumber] = useState(0);
  // Without scripts, or before the first click, the whole run is there.
  const [shown, setShown] = useState(Number.POSITIVE_INFINITY);
  const found = attack.sizes[size];
  const run = found.runs[number % Math.max(1, found.runs.length)];
  const count = run?.rows.length ?? 0;

  useEffect(() => {
    if (shown >= count) return;
    const pause = Math.min(350, (LONGEST * 1000) / count);
    const timer = setTimeout(() => setShown(shown + 1), pause);
    return () => clearTimeout(timer);
  }, [shown, count]);

  const play = () => {
    const calm = matchMedia("(prefers-reduced-motion: reduce)").matches;
    setShown(calm ? Number.POSITIVE_INFINITY : 0);
  };

  return (
    <>
      <fieldset className="choice">
        <legend>What the agent usually pays</legend>
        {SIZES.map((one) => (
          <label key={one}>
            <input
              type="radio"
              name="size"
              checked={size === one}
              onChange={() => {
                setSize(one);
                play();
              }}
            />
            {NAMES[one]}
          </label>
        ))}
      </fieldset>
      {run && (
        <div className="roll">
          <header>
            <p>
              <b>
                Run {(number % found.runs.length) + 1} of {found.runs.length}.
              </b>{" "}
              {run.usual_usd !== null && <>This agent usually pays {dollars(run.usual_usd)}. </>}
              The attack {run.payments === 1 ? "is one payment" : `has ${run.payments} payments`}.
            </p>
            <div className="buttons">
              <button type="button" className="button" onClick={play}>
                Watch it
              </button>
              {found.runs.length > 1 && (
                <button
                  type="button"
                  className="button quiet"
                  onClick={() => {
                    setNumber(number + 1);
                    play();
                  }}
                >
                  Another run
                </button>
              )}
            </div>
          </header>
          {/* biome-ignore lint/a11y/noNoninteractiveTabindex: it scrolls */}
          <ol tabIndex={0} aria-label="The payments of this run">
            {run.rows.slice(0, shown).map((row, n) => (
              // Nothing is ever moved in this list, so the place is a good name.
              // biome-ignore lint/suspicious/noArrayIndexKey: see above
              <li key={n}>
                {typeof row === "number" ? <Gap count={row} /> : <Payment row={row} />}
              </li>
            ))}
          </ol>
          <footer aria-live="polite">{shown >= count && <Outcome run={run} />}</footer>
        </div>
      )}
      <p>
        In all our test weeks, with payments of this size: {percent(found.caught.share)} of{" "}
        {found.caught.of} such attacks had a payment stopped (between {percent(found.caught.low)}{" "}
        and {percent(found.caught.high)} with 95% certainty).{" "}
        {found.tried_usd > 0 &&
          `They tried to take ${dollars(found.tried_usd)}, and got ${dollars(found.stolen_usd)}.`}
      </p>
      <p className="small soft">
        With small payments we let more through on purpose, because each stop costs work. A payment
        on hold goes to a simulated person who answers after 15 minutes, notices 9 of 10 attacks,
        and sometimes does not answer. These numbers about people are assumptions.
      </p>
    </>
  );
}

function Payment({ row }: { row: Row }) {
  const [seconds, usd, payee, isNew, bad, answer, why, paid] = row;
  return (
    <>
      <span className="soft">{seconds < 1 ? "start" : `+${duration(seconds)}`}</span>
      <span>
        {bad ? "Attack" : "Honest"}, to payee {payee}
        {isNew ? " (new)" : ""}
      </span>
      <b>{dollars(usd)}</b>
      <Answer says={answer} />
      {answer !== "allow" && (
        <span className="why">
          {why}
          {answer === "hold" && (paid ? " A person said yes." : " It was not paid.")}
        </span>
      )}
    </>
  );
}

function Gap({ count }: { count: number }) {
  return (
    <span className="why soft">
      {count.toLocaleString("en-US")} more payment{count === 1 ? "" : "s"}
    </span>
  );
}

function Outcome({ run }: { run: SimulatedRun }) {
  const { caught_after, caught_after_seconds, tried_usd, stolen_usd, honest_stopped } = run;
  const after = caught_after_seconds ? `, after ${duration(caught_after_seconds)}` : "";
  return (
    <p>
      <b>
        {caught_after === null
          ? "Not stopped."
          : caught_after === 1
            ? "Stopped at the first payment."
            : `Stopped at payment ${caught_after}${after}.`}
      </b>{" "}
      {tried_usd > 0
        ? `The thief got ${dollars(stolen_usd)} of ${dollars(tried_usd)}.`
        : "This attack does not take money."}
      {honest_stopped > 0 &&
        ` ${honest_stopped} honest payment${honest_stopped === 1 ? " was" : "s were"} stopped too.`}
    </p>
  );
}
