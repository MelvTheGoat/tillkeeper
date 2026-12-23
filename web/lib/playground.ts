import "server-only";
import { headers } from "next/headers";
import { KeeperError } from "./keeper.ts";

/**
 * Talks to the playground: the service that runs the demo agents. Only our own demo has one.
 */

const address = () => process.env.PLAYGROUND_URL;

export function hasPlayground(): boolean {
  return Boolean(address());
}

/** Send a request to the playground, with the visitor's address for its limits. */
export async function play<T>(path: string, body?: unknown, seconds = 20): Promise<T> {
  if (!hasPlayground()) throw new KeeperError("This website runs without demo agents.");
  let reply: Response;
  try {
    reply = await fetch(`${address()}${path}`, {
      method: body === undefined ? "GET" : "POST",
      headers: { "Content-Type": "application/json", "X-Visitor": await visitor() },
      body: body === undefined ? null : JSON.stringify(body),
      cache: "no-store",
      signal: AbortSignal.timeout(seconds * 1000),
    });
  } catch {
    throw new KeeperError("The demo agents do not answer. Please try again later.");
  }
  const data = await reply.json().catch(() => null);
  if (!reply.ok || !data) throw new KeeperError(String(data?.message ?? "That did not work."));
  return data as T;
}

/** Read something that is the same for all visitors. We keep it for some seconds. */
export async function read<T>(path: string, seconds = 10): Promise<T> {
  const reply = await fetch(`${address()}${path}`, {
    next: { revalidate: seconds },
    signal: AbortSignal.timeout(5_000),
  });
  if (!reply.ok) throw new KeeperError("We do not know this any more.", reply.status);
  return (await reply.json()) as T;
}

/** Answer a browser with something from the playground, or say that it is not here. */
export async function watch(path: string, seconds?: number): Promise<Response> {
  const headers = { "Cache-Control": "no-store" };
  if (!hasPlayground()) return new Response(null, { status: 404, headers });
  try {
    return Response.json(await read(path, seconds), { headers });
  } catch (error) {
    const status = error instanceof KeeperError ? error.status : 503;
    return new Response(null, { status, headers });
  }
}

/** Make a made-up owner for this visitor. Returns the key of their session. */
export async function openSandbox(): Promise<string> {
  return (await play<{ session_key: string }>("/guests", {})).session_key;
}

/**
 * Return the visitor's internet address, if the host in front of us tells it.
 *
 * Anybody can write such a header, so we only believe the one that our host sets, and in a list
 * only its last entry. Without one, all visitors share the same limits.
 */
async function visitor(): Promise<string> {
  const name = process.env.VISITOR_ADDRESS_HEADER;
  const value = name ? (await headers()).get(name) : null;
  return value?.split(",").at(-1)?.trim() || "unknown";
}
