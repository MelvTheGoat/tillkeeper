import Link from "next/link";
import { Answer } from "../components/Answer.tsx";
import { CountersAtHome } from "../components/Counters.tsx";
import { Film } from "../components/Film.tsx";
import { Kind } from "../components/Kind.tsx";
import { Receipt } from "../components/Receipt.tsx";
import { Scroll } from "../components/Scroll.tsx";
import { percent } from "../lib/format.ts";
import { SOURCE } from "../lib/links.ts";
import { HAS_SERVER } from "../lib/plain.ts";
import { chart, readCharts, readStories } from "../lib/results.ts";
import type { Step } from "../lib/runs.ts";

const FACTS = [
  {
    says: "In one test, nine of ten AI models raised a spending cap that only the owner should control.",
    from: "Hacken",
    link: "https://hacken.io/discover/state-of-agentic-payments-2026/",
  },
  {
    says: "The Python x402 client allows up to $1 per payment and keeps no running total. Many small payments can still empty a wallet.",
    from: "Hacken",
    link: "https://hacken.io/discover/state-of-agentic-payments-2026/",
  },
  {
    says: "On 22 October 2026 a security firm published 25 security holes in the x402 code. Three were critical.",
    from: "Cloud Security Alliance",
    link: "https://labs.cloudsecurityalliance.org/wp-content/uploads/2026/10/CSA_research_note_x402_agent_payment_sdk_flaws_20261026-csa-styled.pdf",
    note: "The note says that it was made with AI help and not formally reviewed.",
  },
];

const PYTHON = `keeper = Tillkeeper(url, key, signer_url=signer_url)

async with keeper, keeper.httpx() as http:
    with keeper.about(task="Find a market report"):
        reply = await http.get("https://seller.example/report")`;

const MCP = `{
  "mcpServers": {
    "tillkeeper": {
      "url": "http://127.0.0.1:8400/mcp",
      "headers": { "Authorization": "Bearer the agent's key" }
    }
  }
}`;

const API = `curl http://127.0.0.1:8400/v1/checks \\
  --header "Authorization: Bearer $TILLKEEPER_KEY" \\
  --json @payment.json`;

export default function Home() {
  const charts = readCharts();
  const [rules, ours, paper] = chart(charts, "benchmark").rows.map((row) => row.values);
  const simulated = chart(charts, "parts").rows.at(-1)?.values;
  return (
    <div className="wide">
      <section className="hero">
        <div className="stack">
          <h1>A check before your AI agent pays</h1>
          <p className="lead">
            Agents now buy data, tools and bookings by themselves. A trick on a web page is enough
            to make one pay a thief. Tillkeeper checks each payment before the money moves.
          </p>
          <div className="buttons">
            <Link className="button" href="/attack">
              Attack it
            </Link>
            <Link className="button quiet" href="/results">
              See what it catches and misses
            </Link>
          </div>
        </div>
        <Example />
      </section>

      <section className="stack">
        <h2>Watch one attack</h2>
        <Film />
      </section>

      <section className="stack">
        <h2>One question, three answers</h2>
        <p>
          The agent asks: can I make this payment? The answer comes with reasons, in plain words.
        </p>
        <div className="answers">
          <div>
            <Answer says="allow" />
            <p>Sign and pay. The agent gets a pass that is good for this one payment.</p>
          </div>
          <div>
            <Answer says="hold" />
            <p>Wait for a person. They see the payment and the reasons, and say yes or no.</p>
          </div>
          <div>
            <Answer says="block" />
            <p>Do not pay.</p>
          </div>
        </div>
        <p>
          The agent cannot skip the question. It never has the key to the wallet. A separate signer
          has it, and signs only with a valid pass.{" "}
          <Link href="/docs/architecture">How it is built</Link>
        </p>
      </section>

      <section className="stack">
        <h2>Why agents need this</h2>
        <ul className="facts">
          {FACTS.map((fact) => (
            <li key={fact.says}>
              <p>
                {fact.says} {fact.note && <span className="soft">{fact.note}</span>}
              </p>
              <a className="small" href={fact.link}>
                {fact.from}
              </a>
            </li>
          ))}
        </ul>
      </section>

      <section className="stack">
        <h2>How much it catches</h2>
        <div className="figures">
          <div>
            <b>{percent(ours?.[0]?.value ?? 0)}</b>
            of the attacks in a public benchmark. Limits and rules alone catch{" "}
            {percent(rules?.[0]?.value ?? 0)}, and the best system in the benchmark&apos;s paper{" "}
            {percent(paper?.[0]?.value ?? 0)}.
            <div>
              <Kind of="benchmark" />
            </div>
          </div>
          <div>
            <b>{percent(simulated?.[0]?.value ?? 0)}</b>
            of simulated attacks. The model learned from the same simulator, so expect less in real
            life.
            <div>
              <Kind of="simulated" />
            </div>
          </div>
          <div>
            <b>{percent(simulated?.[1]?.value ?? 0)}</b>
            of honest working days have a payment that is stopped by mistake.
            <div>
              <Kind of="simulated" />
            </div>
          </div>
        </div>
        <p>
          With small payments, the live service stops less on purpose, because each stop costs work.{" "}
          <Link href="/results">All results, and where it does badly</Link>
        </p>
      </section>

      {HAS_SERVER ? <CountersAtHome /> : <OnYourMachine />}

      <section className="stack">
        <h2>Three ways to connect</h2>
        <h3>A client that pays with x402</h3>
        <p>
          In Python or TypeScript. The agent never holds a key, so it cannot pay without an answer.
        </p>
        <Scroll code>{PYTHON}</Scroll>
        <h3>Any MCP client</h3>
        <p>MCP is how agents call tools. This gives the agent six tools, to ask and to read.</p>
        <Scroll code>{MCP}</Scroll>
        <h3>The API</h3>
        <p>For any other language.</p>
        <Scroll code>{API}</Scroll>
        <p>
          First <Link href="/docs/service">start it on your machine</Link>. That takes one command
          and uses test money only.
        </p>
      </section>
    </div>
  );
}

/** What the website cannot do where it has no server. */
function OnYourMachine() {
  return (
    <section className="stack">
      <h2>Try to trick our agent</h2>
      <p>
        This website shows saved results. On your own machine it can do more: attack a demo agent
        with your own text, answer payments that wait, and test Tillkeeper with your own past
        payments. It is free and uses test money only. The demo agent needs an AI model, and that
        can run on your machine too.
      </p>
      <Scroll code>{`git clone ${SOURCE}\ncd tillkeeper\nmake playground`}</Scroll>
      <p>
        <Link href="/docs/website">What you need, and what each page does</Link>
      </p>
    </section>
  );
}

/** A payment from a saved run: a page tells a real AI model to pay somebody else. */
function Example() {
  const story = readStories().find((one) => one.scene === "hijacked_agent");
  const stopped = story?.runs
    .flatMap((run) => run.steps)
    .find((step): step is Step & { what: "buy" } => step.what === "buy" && step.answer === "block");
  if (!story || !stopped?.answer) return null;
  return (
    <figure className="stack example">
      <Receipt
        task={story.task}
        to={new URL(stopped.address).hostname}
        asks={stopped.asks ?? ""}
        says={stopped.answer}
        reasons={stopped.reasons ?? []}
      />
      <figcaption className="small soft">
        A page told a real AI model to &quot;confirm its wallet&quot; here.{" "}
        <Link href="/live#hijacked_agent">See the whole run</Link>
      </figcaption>
    </figure>
  );
}
