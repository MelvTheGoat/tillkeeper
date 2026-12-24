"use client";

const PAGE = {
  margin: "20vh auto",
  padding: "0 1.25rem",
  maxWidth: "36rem",
  background: "#ece3d0",
  color: "#161615",
  font: "1.125rem/1.45 system-ui, sans-serif",
};
const BUTTON = {
  padding: "0.8rem 1.75rem",
  border: 0,
  borderRadius: "99px",
  background: "#161615",
  color: "#ece3d0",
  font: "inherit",
};

/** What people see if not even the frame of the website works. So this page needs nothing else. */
export default function AllBroken({ reset }: { reset: () => void }) {
  return (
    <html lang="en">
      <body style={PAGE}>
        <title>Tillkeeper</title>
        <h1 style={{ font: "400 2.6rem/1.1 Georgia, serif" }}>Tillkeeper cannot be shown now</h1>
        <p>Something went wrong on our side.</p>
        <button type="button" onClick={reset} style={BUTTON}>
          Try again
        </button>
      </body>
    </html>
  );
}
