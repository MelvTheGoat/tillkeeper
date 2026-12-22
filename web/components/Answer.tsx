export type Verdict = "allow" | "hold" | "block";

const SIGNS: Record<Verdict, string> = {
  allow: "m3 8.5 3.2 3.2L13 5",
  hold: "M5.5 3.5v9m5-9v9",
  block: "m4 4 8 8m0-8-8 8",
};

/** One of the three answers, with a sign. So nobody has to tell colours apart. */
export function Answer({ says }: { says: Verdict }) {
  return (
    <span className={`answer ${says}`}>
      <svg width="1em" height="1em" viewBox="0 0 16 16" aria-hidden="true">
        <path
          d={SIGNS[says]}
          fill="none"
          stroke="currentColor"
          strokeWidth="2.4"
          strokeLinecap="round"
          strokeLinejoin="round"
        />
      </svg>
      {says}
    </span>
  );
}
