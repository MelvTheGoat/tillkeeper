import type { CSSProperties, ReactNode } from "react";
import { percent } from "../lib/format.ts";
import { type Example, example, reason, timesUsual } from "../lib/home.ts";

/** Three real answers of a sandbox: one allowed, one blocked and one held payment. */
export function Cards({ all }: { all: Example[] }) {
  return (
    <div className="cards">
      <Allowed one={example(all, "allow")} />
      <Blocked one={example(all, "block")} />
      <Held one={example(all, "hold")} />
    </div>
  );
}

const risk = (one: Example) => (one.risk < 0.01 ? "under 1%" : percent(one.risk));

function Blocked({ one }: { one: Example }) {
  const times = timesUsual(one);
  const whole = Math.floor(times);
  return (
    <article className="card">
      <h2>The agent asks to pay</h2>
      <p className="big">{one.asks} USDC</p>
      <p className="tiny">to {one.shop}, for a tide time in Porto</p>
      <div className="times" aria-hidden="true">
        {Array.from({ length: whole }, (_, n) => (
          // biome-ignore lint/suspicious/noArrayIndexKey: they are all the same
          <i key={n} />
        ))}
        <i style={{ flex: times - whole }} />
      </div>
      <p className="ends">
        <span aria-hidden="true">Usual</span>
        <span>{times} times the usual amount</span>
      </p>
      <Why tag="New">{reason(one, "never_paid")}</Why>
      <Why tag="Limit">{reason(one, "new_payees_limit")}</Why>
      <p className="end block">
        <b>Block</b>
        <span>Risk {risk(one)}</span>
      </p>
    </article>
  );
}

/** Half a circle, from no risk on the left to 100% on the right. */
const [WIDTH, RADIUS] = [292, 110];
const HALF = `M36 128a${RADIUS} ${RADIUS} 0 0 1 220 0`;

function Allowed({ one }: { one: Example }) {
  // The first bit of the curve is always there, or nobody would see where it starts.
  const share = Math.max(0.04, one.risk);
  const angle = Math.PI * (1 - share);
  const [x, y] = [WIDTH / 2 + RADIUS * Math.cos(angle), 128 - RADIUS * Math.sin(angle)];
  return (
    <article className="card side">
      <h2>The weather in Lisbon</h2>
      <svg viewBox={`0 0 ${WIDTH} 136`} aria-hidden="true">
        <path d={HALF} pathLength={1} />
        <path d={HALF} pathLength={1} strokeDasharray={`${share} 1`} className="part" />
        <circle cx={x.toFixed(1)} cy={y.toFixed(1)} r="11" className="ring" />
        <circle cx={x.toFixed(1)} cy={y.toFixed(1)} r="4" className="dot-in" />
      </svg>
      <p className="gauge">
        <span className="big">{risk(one)}</span> <span className="tiny">Risk</span>
      </p>
      <Why>{one.asks} USDC, inside every limit.</Why>
      <p className="end allow">
        <b>Allow</b>
        <span>Sign and pay</span>
      </p>
    </article>
  );
}

function Held({ one }: { one: Example }) {
  const quote = { width: percent(Number(one.quote) / Number(one.asks)) } as CSSProperties;
  return (
    <article className="card side">
      <h2>The price of olive oil</h2>
      <i className="amount quoted" style={quote} />
      <p className="ends">Quote {one.quote}</p>
      <i className="amount" />
      <p className="ends">Asked {one.asks}</p>
      <Why>{reason(one, "price_above_quote")}</Why>
      <p className="end hold">
        <b>Hold</b>
        <span>A person decides</span>
      </p>
    </article>
  );
}

function Why({ tag, children }: { tag?: string; children: ReactNode }) {
  return (
    <p className="reason">
      <span>{children}</span>
      {tag && <em aria-hidden="true">{tag}</em>}
    </p>
  );
}
