import type { Metadata } from "next";
import Link from "next/link";
import { HAS_SERVER } from "../lib/plain.ts";

export const metadata: Metadata = { title: "Page not found", alternates: { canonical: null } };

export default function NotFound() {
  return (
    <article className="wide stack">
      <h1>This page does not exist</h1>
      <p>The address may have a mistake in it, or the page has moved.</p>
      {!HAS_SERVER && (
        <p>
          Are you looking for Break it, Your data, Approvals or Forecast? They need a server, and
          this public website has none.{" "}
          <Link href="/docs/website">Start the whole website on your machine</Link> to use them.
        </p>
      )}
      <p>
        <Link href="/">Go to the first page</Link>, or <Link href="/docs">look in the docs</Link>.
      </p>
    </article>
  );
}
