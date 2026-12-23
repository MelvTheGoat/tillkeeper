"use client";

import Link from "next/link";

/** What people see if a page cannot be shown. The server's log says why. */
export default function Broken({ reset }: { reset: () => void }) {
  return (
    <article className="wide stack">
      <h1>This page cannot be shown now</h1>
      <p>
        Something went wrong on our side. If you were answering or changing something, look at it
        again before you repeat it.
      </p>
      <p>
        <button type="button" onClick={reset}>
          Try again
        </button>
      </p>
      <p>
        <Link href="/">Go to the first page</Link>
      </p>
    </article>
  );
}
