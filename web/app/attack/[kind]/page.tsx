import type { Metadata } from "next";
import { AttackView } from "../../../components/AttackView.tsx";
import { readAttacks } from "../../../lib/results.ts";
import { words } from "../../../lib/runs.ts";

type Props = { params: Promise<{ kind: string }> };

export const dynamicParams = false;

export function generateStaticParams() {
  return readAttacks().map(({ id }) => ({ kind: id }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const { kind } = await params;
  const says = readAttacks().find(({ id }) => id === kind)?.says;
  return {
    title: `${words(kind)}, an attack`,
    description: `${says}. Watch what Tillkeeper stops and misses.`,
  };
}

export default async function OneAttack({ params }: Props) {
  return <AttackView id={(await params).kind} />;
}
