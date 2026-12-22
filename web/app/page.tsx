import Link from "next/link";

export default function Home() {
  return (
    <div className="wide stack">
      <h1>A check before your AI agent pays</h1>
      <p className="lead">
        Tillkeeper looks at each payment before the money moves, and says allow, hold or block, with
        reasons.
      </p>
      <p>
        <Link href="/docs">Read the docs</Link>
      </p>
    </div>
  );
}
