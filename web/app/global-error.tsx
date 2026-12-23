"use client";

/** What people see if not even the frame of the website works. So this page needs nothing else. */
export default function AllBroken({ reset }: { reset: () => void }) {
  return (
    <html lang="en">
      <body>
        <title>Tillkeeper</title>
        <h1>Tillkeeper cannot be shown now</h1>
        <p>Something went wrong on our side.</p>
        <button type="button" onClick={reset}>
          Try again
        </button>
      </body>
    </html>
  );
}
