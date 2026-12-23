import "server-only";
import { cookies, headers } from "next/headers";
import { redirect } from "next/navigation";
import type { ErrorReply } from "./api.ts";
import { isPrivateWay } from "./https.ts";

/**
 * Talks to the Tillkeeper API for a person who has logged in.
 *
 * The session key stays in a cookie that scripts in the browser cannot read.
 */

const COOKIE = "tillkeeper_session";
const HOURS = 12;
const NO_ANSWER = "Tillkeeper does not answer. Look if your change is there before you try again.";

export class KeeperError extends Error {
  readonly status: number;

  constructor(message: string, status = 503) {
    super(message);
    this.status = status;
  }
}

export async function keepSession(key: string): Promise<void> {
  const overHttps = (await headers()).get("x-forwarded-proto") === "https";
  (await cookies()).set(COOKIE, key, {
    httpOnly: true,
    sameSite: "strict",
    secure: overHttps,
    maxAge: HOURS * 3600,
    path: "/",
  });
}

export async function forgetSession(): Promise<void> {
  (await cookies()).delete(COOKIE);
}

/** Ask the API something. Without a valid session, the person has to log in again. */
export async function ask<T>(path: string, method = "GET", body?: unknown): Promise<T> {
  const key = (await cookies()).get(COOKIE)?.value;
  if (!key) redirect("/login");
  const reply = await send(path, method, body, { Authorization: `Bearer ${key}` });
  if (reply.status === 401) redirect("/login");
  return read<T>(reply);
}

/** Can this visitor send a password without somebody on the way reading it? */
export async function canSendSecrets(): Promise<boolean> {
  const sent = await headers();
  return isPrivateWay(sent.get("host"), sent.get("x-forwarded-proto"));
}

export async function logIn(owner: string, name: string, password: string): Promise<string> {
  const reply = await send("/v1/login", "POST", { owner, name, password });
  return (await read<{ session_key: string }>(reply)).session_key;
}

async function send(path: string, method: string, body?: unknown, more?: Record<string, string>) {
  const address = process.env.TILLKEEPER_URL ?? "http://127.0.0.1:8400";
  try {
    return await fetch(`${address}${path}`, {
      method,
      headers: { "Content-Type": "application/json", ...more },
      body: body === undefined ? null : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(10_000),
    });
  } catch {
    throw new KeeperError(NO_ANSWER);
  }
}

async function read<T>(reply: Response): Promise<T> {
  if (reply.ok) return (reply.status === 204 ? undefined : await reply.json()) as T;
  // Something between us and the API, such as a load balancer, may answer in its own way.
  const said = (await reply.json().catch(() => null)) as Partial<ErrorReply> | null;
  if (!said?.error) throw new KeeperError(NO_ANSWER);
  throw new KeeperError([said.error.message, ...said.error.fields].join(" "));
}
