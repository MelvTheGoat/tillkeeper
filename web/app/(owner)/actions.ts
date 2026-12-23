"use server";

import { revalidatePath } from "next/cache";
import { redirect } from "next/navigation";
import type { Policy } from "../../lib/api.ts";
import {
  ask,
  canSendSecrets,
  forgetSession,
  KeeperError,
  keepSession,
  logIn,
} from "../../lib/keeper.ts";
import { openSandbox } from "../../lib/playground.ts";

/** What a form shows after it was sent. */
export type Said = { ok: boolean; text: string; key?: string } | null;

const field = (form: FormData, name: string) => String(form.get(name) ?? "");

/** Do something, and turn a refusal into a sentence for the form. */
async function tell(work: () => Promise<Said>): Promise<Said> {
  try {
    const said = await work();
    revalidatePath("/", "layout");
    return said;
  } catch (error) {
    if (error instanceof KeeperError) return { ok: false, text: error.message };
    throw error;
  }
}

export async function logInWithForm(_: Said, form: FormData): Promise<Said> {
  const said = await tell(async () => {
    if (!(await canSendSecrets())) throw new KeeperError("Log in over HTTPS.");
    await keepSession(
      await logIn(field(form, "owner"), field(form, "name"), field(form, "password")),
    );
    return null;
  });
  return said ?? redirect("/approvals");
}

export async function enterSandbox(_: Said, _form: FormData): Promise<Said> {
  const said = await tell(async () => {
    await keepSession(await openSandbox());
    return null;
  });
  return said ?? redirect("/approvals");
}

export async function logOut(): Promise<void> {
  await ask("/v1/logout", "POST").catch((error) => {
    if (!(error instanceof KeeperError)) throw error;
  });
  await forgetSession();
  redirect("/login");
}

export async function answerHold(_: Said, form: FormData): Promise<Said> {
  const approve = field(form, "answer") === "yes";
  return tell(async () => {
    const id = encodeURIComponent(field(form, "decision_id"));
    await ask(`/v1/holds/${id}/answer`, "POST", { approve });
    return { ok: true, text: approve ? "You said yes." : "You said no." };
  });
}

export async function lookBack(_: Said, form: FormData): Promise<Said> {
  const fine = field(form, "answer") === "yes";
  return tell(async () => {
    const id = encodeURIComponent(field(form, "decision_id"));
    await ask(`/v1/decisions/${id}/review`, "POST", { fine });
    return { ok: true, text: "Thank you. Tillkeeper learns from this." };
  });
}

export async function savePolicy(_: Said, form: FormData): Promise<Said> {
  return tell(async () => {
    // Browsers send line ends in the style of Windows.
    const text = field(form, "text").replaceAll("\r\n", "\n");
    const { version } = await ask<Policy>("/v1/policy", "PUT", { text });
    return { ok: true, text: `Saved as version ${version}. It holds from the next payment on.` };
  });
}

export async function setStop(_: Said, form: FormData): Promise<Said> {
  const on = field(form, "on") === "yes";
  const stop = { kind: field(form, "kind"), target: field(form, "target").trim() };
  return tell(async () => {
    await ask(on ? "/v1/stops" : "/v1/stops/remove", "POST", stop);
    return { ok: true, text: on ? "Stopped." : "Started again." };
  });
}

export async function makeKey(_: Said, form: FormData): Promise<Said> {
  return tell(async () => {
    const agent = field(form, "agent").trim();
    const { key } = await ask<{ key: string }>("/v1/keys", "POST", { agent });
    return { ok: true, text: `The key for ${agent}. Copy it now: we cannot show it again.`, key };
  });
}

export async function revokeKey(_: Said, form: FormData): Promise<Said> {
  return tell(async () => {
    await ask(`/v1/keys/${encodeURIComponent(field(form, "key_id"))}`, "DELETE");
    return { ok: true, text: "This key no longer works." };
  });
}
