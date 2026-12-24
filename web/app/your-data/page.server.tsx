import type { Metadata } from "next";
import Link from "next/link";
import { OwnReport } from "../../components/OwnReport.tsx";
import { hasPlayground } from "../../lib/playground.ts";

export const metadata: Metadata = {
  title: "Your data",
  description: "See what Tillkeeper would have done with your own past payments.",
};
export const dynamic = "force-dynamic";

export default function YourData() {
  return (
    <>
      <section className="stage">
        <h1>Try it on your own payments</h1>
        <p className="lead">
          Choose a file of past payments. You see what Tillkeeper would have stopped, how much work
          that is for a person, and what it means in money.
        </p>
        <p className="note">
          Your browser reads the file. It sends only the columns that you choose, and gives every
          payee and agent another name first. Times and amounts stay as they are. We work out the
          report and keep nothing. <Link href="/docs/privacy">What happens to your details</Link>
        </p>
      </section>
      <div className="wide">
        {hasPlayground() ? (
          <OwnReport />
        ) : (
          <section className="stack">
            <h2>Not here at the moment</h2>
            <p>This website runs without the part that writes reports.</p>
          </section>
        )}
        <section className="stack">
          <h2>Or keep the file on your own machine</h2>
          <p>
            The command line tool writes the same report without any website. It also reads Parquet
            files, has no limit for the size, and can use your own limits.{" "}
            <Link href="/docs/bring-your-own-data">How to do it</Link>
          </p>
          <pre>
            <code>tillkeeper replay payments.csv</code>
          </pre>
        </section>
      </div>
    </>
  );
}
