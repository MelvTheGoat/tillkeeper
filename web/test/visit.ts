/** Look at pages the way people do, in a real browser. */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { createServer } from "node:http";
import { createRequire } from "node:module";
import type { AddressInfo } from "node:net";
import { type Browser, type BrowserContext, chromium, type Page } from "playwright-core";
import { SESSION } from "./fakes.ts";

const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");

export function launch(): Promise<Browser> {
  const path = process.env.CHROMIUM_PATH;
  return chromium.launch(path ? { executablePath: path } : { channel: "chrome" });
}

/** Ask the machine for a port that nobody uses. */
export async function freePort(): Promise<number> {
  const probe = createServer();
  await new Promise<void>((done) => probe.listen(0, "127.0.0.1", done));
  const { port } = probe.address() as AddressInfo;
  await new Promise((done) => probe.close(done));
  return port;
}

type Look = { colorScheme?: "light" | "dark"; width?: number; loggedIn?: boolean };

type Work = (page: Page, context: BrowserContext) => Promise<void>;

/** Open pages of a website, and collect everything that should not happen there. */
export function visitor(browser: Browser, site: string) {
  return (look: Look, work: Work) => visit(browser, site, look, work);
}

async function visit(browser: Browser, site: string, look: Look, work: Work) {
  const context = await browser.newContext({
    colorScheme: look.colorScheme ?? "light",
    viewport: { width: look.width ?? 1280, height: 900 },
    reducedMotion: "reduce",
  });
  if (look.loggedIn) {
    await context.addCookies([{ name: "tillkeeper_session", value: SESSION, url: site }]);
  }
  const page = await context.newPage();
  const wrong: string[] = [];
  page.on("console", (m) => {
    if (m.type() === "error" || m.type() === "warning") wrong.push(m.text());
  });
  page.on("response", (reply) => {
    if (reply.status() >= 400) wrong.push(`${reply.status()} ${reply.url()}`);
  });
  page.on("pageerror", (error) => wrong.push(error.message));
  page.on("dialog", (dialog) => {
    wrong.push(`a script ran: ${dialog.message()}`);
    dialog.dismiss();
  });
  page.on("request", (request) => {
    if (!/^(data:|blob:)/.test(request.url()) && !request.url().startsWith(site)) {
      wrong.push(`a request to somebody else: ${request.url()}`);
    }
  });
  await work(page, context);
  await context.close();
  assert.deepEqual(wrong, []);
}

type Finding = { id: string; nodes: { html: string; failureSummary: string }[] };

export async function check(page: Page, address: string) {
  await page.goto(address, { waitUntil: "networkidle" });
  const tooWide = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  assert.ok(tooWide <= 0, `${address} is ${tooWide} pixels too wide`);
  await page.evaluate(axe);
  const found = (await page.evaluate("axe.run()")) as { violations: Finding[] };
  const said = found.violations.map(({ id, nodes }) => `${id}: ${nodes[0]?.html}`);
  assert.deepEqual(said, [], `${address} is hard to use for some people`);
}
