/** Stand-ins for the Tillkeeper API and the playground, with answers that we saved. */

import { readFileSync } from "node:fs";
import { createServer, type IncomingMessage, type Server } from "node:http";
import type { AddressInfo } from "node:net";
import { join } from "node:path";

export type Call = { method: string; path: string; key: string | undefined; body: unknown };

export const SESSION = "session-key-for-tests";
export const NASTY = "<script>alert(1)</script><img src=x onerror=alert(2)>";

async function bodyOf(request: IncomingMessage): Promise<unknown> {
  let text = "";
  for await (const part of request) text += part;
  return text ? JSON.parse(text) : null;
}

type Reply = { status?: number; body: unknown };

async function serve(answer: (call: Call) => Reply): Promise<{ server: Server; calls: Call[] }> {
  const calls: Call[] = [];
  const server = createServer(async (request, response) => {
    const call = {
      method: request.method ?? "",
      path: new URL(request.url ?? "", "http://x").pathname,
      key: request.headers.authorization,
      body: await bodyOf(request),
    };
    calls.push(call);
    const { status = 200, body } = answer(call);
    response.writeHead(status, { "Content-Type": "application/json" });
    response.end(JSON.stringify(body));
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
  return { server, calls };
}

export const addressOf = (server: Server) =>
  `http://127.0.0.1:${(server.address() as AddressInfo).port}`;

/** The API. A Python test checks that these answers still look like the real ones. */
export function fakeKeeper() {
  const saved = JSON.parse(readFileSync(join(import.meta.dirname, "api.json"), "utf8"));
  const refused = { error: { message: "This key or session is not valid.", fields: [] } };
  return serve(({ method, path, key }) => {
    if (path === "/v1/login") return { body: { session_key: SESSION } };
    if (key !== `Bearer ${SESSION}`) return { status: 401, body: refused };
    if (method === "GET" && path in saved) return { body: saved[path] };
    if (path === "/v1/policy") {
      const message = "Line 5: this must be an amount.";
      return { status: 400, body: { error: { message, fields: [] } } };
    }
    return { body: path === "/v1/keys" ? { key: "tk_shown_once" } : {} };
  });
}
