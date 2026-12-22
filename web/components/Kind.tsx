const NAMES = {
  benchmark: "Public benchmark",
  simulated: "Simulated",
  "test-chain": "AI agents with test money",
  visitors: "Visitors of this website",
  own: "Your own data",
} as const;

/** Say where a number comes from. The kinds are never mixed. */
export function Kind({ of }: { of: keyof typeof NAMES }) {
  return <span className="kind">{NAMES[of]}</span>;
}
