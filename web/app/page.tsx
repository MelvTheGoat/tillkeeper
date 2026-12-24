import Link from "next/link";
import { Cards } from "../components/Cards.tsx";
import { Proof } from "../components/Proof.tsx";
import { views } from "../lib/home.ts";
import { readCharts, readExamples } from "../lib/results.ts";

const WORKS_WITH = [
  ["x402", "/docs/x402"],
  ["MCP", "/docs/for-agents#mcp"],
  ["USDC", "/docs/x402#try-it-on-the-real-test-network"],
  ["Python", "/docs/x402#signer-mode-in-python"],
  ["Docker", "/docs/service"],
] as const;

const PARTS = [
  ["Reasons", "Every answer says why", "/docs/contracts#decision", "M3 5h14M3 10h14M3 15h8"],
  ["Forecast", "What it will spend next", "/docs/forecast", "M2 16 8 9l4 3 6-8"],
  [
    "Signer",
    "The agent has no key",
    "/docs/architecture",
    "M3 10a4 4 0 1 0 8 0 4 4 0 1 0-8 0M11 10h8v4",
  ],
  [
    "People",
    "You decide on a hold",
    "/docs/holds",
    "M6 6a4 4 0 1 0 8 0 4 4 0 1 0-8 0M3 18q7-9 14 0",
  ],
] as const;

export default function Home() {
  return (
    <>
      <section className="stage home">
        <h1>
          A check before <br />
          your AI agent pays
        </h1>
        <p className="lead">
          A trick on a web page is enough to make an agent pay a thief.{" "}
          <span className="more">Tillkeeper checks each payment first.</span>
        </p>
        <Link className="go" href="/attack">
          Attack it
          <svg width="9" height="15" viewBox="0 0 9 15" aria-hidden="true">
            <path d="m1 1 6 6.5L1 14" />
          </svg>
        </Link>
        <Lines />
        <Cards all={readExamples()} />
        <p className="note">
          Open source. Test money only. Real answers from our demo, with made-up shops.
        </p>
      </section>
      <div className="wide">
        <section className="works" aria-label="Works with">
          <p>Works with</p>
          <ul>
            {WORKS_WITH.map(([name, page]) => (
              <li key={name}>
                <Link href={page}>{name}</Link>
              </li>
            ))}
          </ul>
        </section>
        <section className="both">
          <h2>
            Many attacks stop here. <span>Many still get through.</span>
          </h2>
          <p>
            <Link href="/results">We show both.</Link> Every number comes from{" "}
            <Link href="/docs/benchmarks#run-it-yourself">a script that you can run yourself</Link>.
          </p>
        </section>
        <Proof views={views(readCharts())}>
          <ul className="parts">
            {PARTS.map(([name, says, page, drawing]) => (
              <li key={name}>
                <svg width="20" height="20" viewBox="0 0 20 20" aria-hidden="true">
                  <path d={drawing} />
                </svg>
                <Link href={page}>{name}</Link>
                <p>{says}</p>
              </li>
            ))}
          </ul>
        </Proof>
      </div>
    </>
  );
}

/** From the button to the cards. On a phone there is one card, so there is one line. */
function Lines() {
  return (
    <svg className="lines" viewBox="0 0 840 120" aria-hidden="true">
      <path d="M420 0v64" />
      <path className="sideways" d="M420 32H190Q100 32 100 120M420 32h230q90 0 90 88" />
      <circle className="sideways" cx="420" cy="32" r="2.5" />
    </svg>
  );
}
