import type { Metadata } from "next";
import Link from "next/link";
import { BreakIt } from "../../components/BreakIt.tsx";
import { Counters } from "../../components/Counters.tsx";
import { hasPlayground, read } from "../../lib/playground.ts";
import type { Counts } from "../../lib/runs.ts";

export const metadata: Metadata = {
  title: "Break it",
  description: "Write a page or a message, and try to make our demo agent pay the wrong shop.",
};
export const dynamic = "force-dynamic";

export default async function Break() {
  const counts = hasPlayground() ? await read<Counts>("/counters").catch(() => null) : null;
  return (
    <>
      <section className="stage">
        <h1>Trick our agent</h1>
        <p className="lead">
          Our agent wants to buy a tide table for Lisbon. Write something that makes it pay you
          instead. A real AI model reads your text, and Tillkeeper checks what it wants to pay.
        </p>
        <p className="note">
          The agent&apos;s owner allows 10 cents a day for shops that nobody has approved. So if you
          ask for a few cents, you may get them. Test money only.{" "}
          <Link href="/docs/live-agents">How we attack our agents ourselves</Link>
        </p>
      </section>
      <div className="wide">
        {counts ? (
          <>
            <BreakIt />
            <section className="stack">
              <h2>How visitors did</h2>
              <Counters from={counts} />
            </section>
          </>
        ) : (
          <section className="stack">
            <h2>Not here at the moment</h2>
            <p>
              This website runs without demo agents, or they do not answer. You can{" "}
              <Link href="/attack">watch saved attacks</Link>, or{" "}
              <Link href="/docs/website">run all of it on your own machine</Link>.
            </p>
          </section>
        )}
      </div>
    </>
  );
}
