import type { ReactNode } from "react";
import { AttackMenu } from "../../components/AttackMenu.tsx";
import { Kind } from "../../components/Kind.tsx";
import { readAttacks } from "../../lib/results.ts";
import { words } from "../../lib/runs.ts";

export default function AttackLayout({ children }: { children: ReactNode }) {
  const menu = readAttacks().map(({ id }) => ({ id, name: words(id) }));
  return (
    <div className="wide">
      <section className="stack">
        <h1>Attack it</h1>
        <p className="lead">
          Pick an attack and how much money is at stake. See when Tillkeeper stops it, and what gets
          through first.
        </p>
        <p>
          <Kind of="simulated" /> These attacks come from simulated weeks that the risk model has
          never seen. The same code as in the live service checked each payment. Chance picked the
          three runs of each attack, so you also see the ones that we miss.
        </p>
      </section>
      <section className="picker">
        <AttackMenu menu={menu} />
        <div>{children}</div>
      </section>
    </div>
  );
}
