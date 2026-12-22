import type { Metadata } from "next";
import { AttackView } from "../../components/AttackView.tsx";
import { FIRST_ATTACK } from "../../lib/links.ts";

export const metadata: Metadata = {
  title: "Attack it",
  description: "Pick an attack on a paying agent, and watch what Tillkeeper stops and misses.",
};

export default function Attack() {
  return <AttackView id={FIRST_ATTACK} />;
}
