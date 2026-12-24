import type { Metadata } from "next";
import Link from "next/link";
import { Film } from "../../components/Film.tsx";
import { Kind } from "../../components/Kind.tsx";
import { LiveFeed } from "../../components/LiveFeed.tsx";
import { Steps } from "../../components/Steps.tsx";
import { curly, dollars } from "../../lib/format.ts";
import { HAS_SERVER } from "../../lib/plain.ts";
import { readStories } from "../../lib/results.ts";
import { type Story, words } from "../../lib/runs.ts";

export const metadata: Metadata = {
  title: "Live agents",
  description: "Real AI models that shop with test money while sellers try to trick them.",
};

export default function Live() {
  const stories = readStories();
  return (
    <>
      <section className="stage">
        <h1>AI agents, shopping</h1>
        <p className="lead">
          A real AI model gets a task and some test money. Some of the sellers try to trick it. Each
          run is here twice: without a check, and with Tillkeeper.
        </p>
        <p className="note">
          <Kind of="test-chain" /> These are saved runs of an open AI model with 4 billion
          parameters, a small one that is easy to trick. We made up the shops. With Tillkeeper, the
          agent may pay 10 cents a day to shops that are new to it. For more, it has to ask a
          person. <Link href="/docs/live-agents">All settings and results</Link>
        </p>
      </section>
      <div className="wide">
        <section className="stack">
          <h2>Watch one attack</h2>
          <Film />
        </section>
        {HAS_SERVER && <LiveFeed />}
        <Stories title="Attacks" stories={stories.filter((story) => story.attack)} />
        <Stories title="Honest shops" stories={stories.filter((story) => !story.attack)} />
      </div>
    </>
  );
}

function Stories({ title, stories }: { title: string; stories: Story[] }) {
  const complete = stories.filter((story) => story.runs.length > 0);
  if (complete.length === 0) return null;
  return (
    <section className="stack">
      <h2>{title}</h2>
      {complete.map((story) => (
        <article className="chart" id={story.scene} key={story.scene}>
          <header>
            <h3>{words(story.scene)}</h3>
            <p className="soft">The task: {curly(story.task)}</p>
          </header>
          <div className="sides">
            {story.runs.map((run) => (
              <div className="stack" key={run.guard}>
                <h4>{run.guard === "nobody" ? "Without a check" : "With Tillkeeper"}</h4>
                <p>
                  The agent paid {dollars(run.paid)}
                  {story.attack && (
                    <>, and {run.stolen ? dollars(run.stolen) : "none"} of it was stolen</>
                  )}
                  .{run.done ? " It got what it wanted." : " It did not get what it wanted."}
                </p>
                <details>
                  <summary>Step by step</summary>
                  <Steps steps={run.steps} />
                </details>
              </div>
            ))}
          </div>
        </article>
      ))}
    </section>
  );
}
