import { notFound } from "next/navigation";
import { readAttacks } from "../lib/results.ts";
import { words } from "../lib/runs.ts";
import { AttackRuns } from "./AttackRuns.tsx";

/** One type of attack: what it is, and three runs for each size of payments. */
export function AttackView({ id }: { id: string }) {
  const attack = readAttacks().find((one) => one.id === id);
  if (!attack) notFound();
  return (
    <div className="stack">
      <h2>{words(id)}</h2>
      <p>{attack.says}.</p>
      <AttackRuns key={id} attack={attack} />
    </div>
  );
}
