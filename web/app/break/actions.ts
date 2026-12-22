"use server";

import { KeeperError } from "../../lib/keeper.ts";
import { play } from "../../lib/playground.ts";

export type Started = { name: string } | { problem: string } | null;

/** Give the visitor's text to the demo agent. */
export async function startTry(_: Started, form: FormData): Promise<Started> {
  const attempt = {
    where: String(form.get("where")),
    title: String(form.get("title") || "Tide table for Lisbon"),
    text: String(form.get("text") ?? ""),
    cents: Math.round(Number(form.get("price")) * 100),
  };
  try {
    return await play<{ name: string }>("/tries", attempt);
  } catch (error) {
    if (error instanceof KeeperError) return { problem: error.message };
    throw error;
  }
}
