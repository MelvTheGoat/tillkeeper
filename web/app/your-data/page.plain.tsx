import type { Metadata } from "next";
import Link from "next/link";
import { ReportView } from "../../components/ReportView.tsx";
import { Scroll } from "../../components/Scroll.tsx";
import { SOURCE } from "../../lib/links.ts";
import { readExampleReport } from "../../lib/results.ts";

export const metadata: Metadata = {
  title: "Your data",
  description: "See what Tillkeeper would have done with your own past payments, on your machine.",
};

const TRY = `git clone ${SOURCE}
cd tillkeeper
uv run tillkeeper replay examples/payments.csv --mapping examples/mapping.toml`;

/** The page for the website without a server. Nobody can send a file here, so it shows how to. */
export default function YourData() {
  return (
    <>
      <section className="stage">
        <h1>Try it on your own payments</h1>
        <p className="lead">
          Take a list of past payments. See what Tillkeeper would have stopped, how much work that
          is for a person, and what it means in money.
        </p>
        <p className="note">
          This happens on your own machine. Your file never comes to this website, and nothing
          leaves your computer.
        </p>
      </section>
      <div className="wide">
        <section className="stack">
          <h2>Start with our example</h2>
          <p>
            You need <a href="https://docs.astral.sh/uv/">uv</a>, a free tool that installs Python
            and our packages.
          </p>
          <Scroll code>{TRY}</Scroll>
          <p>
            Then use your own file. It needs a time, a payee and an amount for each payment.{" "}
            <Link href="/docs/bring-your-own-data">How to use your own file</Link>
          </p>
        </section>
        <section className="stack">
          <h2>What you get</h2>
          <p>This is the report about our example, which comes from our simulator.</p>
          <ReportView report={readExampleReport()} example />
        </section>
      </div>
    </>
  );
}
