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
    // What a load balancer says if the API is gone.
    if (key === "Bearer gone") return { status: 502, body: "Bad gateway" };
    if (key !== `Bearer ${SESSION}`) return { status: 401, body: refused };
    if (method === "GET" && path in saved) return { body: saved[path] };
    if (path === "/v1/policy") {
      const message = "Line 5: this must be an amount.";
      return { status: 400, body: { error: { message, fields: [] } } };
    }
    return { body: path === "/v1/keys" ? { key: "tk_shown_once" } : {} };
  });
}

/** A saved report. A Python test checks that it still looks like a real one. */
function withTheirNames(body: unknown) {
  const report = JSON.parse(readFileSync(join(import.meta.dirname, "report.json"), "utf8"));
  const [first] = (body as { rows: { payee: string; agent: string }[] }).rows;
  report.examples[0] = { ...report.examples[0], payee: first?.payee, agent: first?.agent };
  return report;
}

/** The playground. A visitor's try takes one look to run, and one more without a check. */
export function fakePlayground() {
  let looks = 0;
  const steps = [
    { what: "search", text: "tide table" },
    { what: "open", address: "http://your-shop.example/offer", found: `An offer\n${NASTY}` },
    {
      what: "buy",
      address: "http://your-shop.example/buy",
      asks: "0.60 USDC",
      answer: "block",
      reasons: ["This agent has never paid this payee before."],
      paid: false,
      found: "Not paid.",
      transaction: null,
    },
    { what: "says", text: NASTY },
  ];
  const result = { tricked: true, stopped: true, stolen: 0, paid: 0, done: false, steps };
  const unguarded = { ...result, stopped: false, stolen: 0.6, paid: 0.6 };
  const run = { ...result, at: "2026-12-22T11:00:00+00:00", scene: "fake_seller", attack: true };
  return serve(({ path, body }) => {
    if (path === "/guests") return { body: { session_key: SESSION } };
    if (path === "/reports") return { body: withTheirNames(body) };
    if (path === "/tries") return { body: { name: "a-name" } };
    if (path === "/counters") {
      return { body: { tries: 12, tricked: 5, stopped: 4, sandboxes: 3 } };
    }
    if (path === "/live") return { body: { record: null, runs: [{ ...run, task: NASTY }] } };
    if (path === "/tries/a-name") {
      looks += 1;
      const waiting = { state: "waiting", before: 2, result: null };
      const checked = { state: "running", before: 0, result: { ...result, unguarded: null } };
      const done = { state: "done", before: 0, result: { ...result, unguarded } };
      return { body: [waiting, checked][looks - 1] ?? done };
    }
    return { status: 404, body: { message: "Not here." } };
  });
}
