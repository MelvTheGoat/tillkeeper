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
  return { title: `${words((await params).kind)}, an attack` };
}

export default async function OneAttack({ params }: Props) {
  return <AttackView id={(await params).kind} />;
}
