/** The built website in a real browser: `npm run build` first. */

import assert from "node:assert/strict";
import { type ChildProcess, spawn } from "node:child_process";
import { readFileSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { createRequire } from "node:module";
import type { AddressInfo } from "node:net";
import { after, before, test } from "node:test";
import { type Browser, type BrowserContext, chromium, type Page } from "playwright-core";
import { addressOf, type Call, fakeKeeper, fakePlayground, NASTY, SESSION } from "./fakes.ts";

const axe = readFileSync(createRequire(import.meta.url).resolve("axe-core/axe.min.js"), "utf8");
const OPEN_PAGES = [
  "/",
  "/live",
  "/attack",
  "/results",
  "/your-data",
  "/docs",
  "/docs/service",
  "/login",
];
const OWNER_PAGES = ["/approvals", "/forecast", "/budgets", "/agents"];

let keeper: { server: Server; calls: Call[] };
let playground: { server: Server; calls: Call[] };
let site: ChildProcess;
let SITE = "";
let browser: Browser;

/** Ask the machine for a port that nobody uses. */
async function freePort(): Promise<number> {
  const probe = createServer();
  await new Promise<void>((done) => probe.listen(0, "127.0.0.1", done));
  const { port } = probe.address() as AddressInfo;
  await new Promise((done) => probe.close(done));
  return port;
}

before(async () => {
  [keeper, playground] = await Promise.all([fakeKeeper(), fakePlayground()]);
  const port = await freePort();
  SITE = `http://127.0.0.1:${port}`;
  site = spawn("node", ["node_modules/next/dist/bin/next", "start", "-p", String(port)], {
    env: {
      ...process.env,
      TILLKEEPER_URL: addressOf(keeper.server),
      PLAYGROUND_URL: addressOf(playground.server),
      NEXT_TELEMETRY_DISABLED: "1",
    },
    stdio: "ignore",
  });
  for (let tries = 0; ; tries += 1) {
    if (
      await fetch(SITE).then(
        (reply) => reply.ok,
        () => false,
      )
    )
      break;
    assert.ok(tries < 120, "the website did not start");
    await new Promise((later) => setTimeout(later, 250));
  }
  const path = process.env.CHROMIUM_PATH;
  browser = await chromium.launch(path ? { executablePath: path } : { channel: "chrome" });
});

after(async () => {
  await browser?.close();
  site?.kill();
  keeper?.server.close();
  playground?.server.close();
});

type Look = { colorScheme?: "light" | "dark"; width?: number; loggedIn?: boolean };

/** Open a page, and collect everything that should not happen there. */
async function visit(look: Look, work: (page: Page, context: BrowserContext) => Promise<void>) {
  const context = await browser.newContext({
    colorScheme: look.colorScheme ?? "light",
    viewport: { width: look.width ?? 1280, height: 900 },
    reducedMotion: "reduce",
  });
  if (look.loggedIn) {
    await context.addCookies([{ name: "tillkeeper_session", value: SESSION, url: SITE }]);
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
    if (!/^(data:|blob:)/.test(request.url()) && !request.url().startsWith(SITE)) {
      wrong.push(`a request to somebody else: ${request.url()}`);
    }
  });
  await work(page, context);
  await context.close();
  assert.deepEqual(wrong, []);
}

type Finding = { id: string; nodes: { html: string; failureSummary: string }[] };

async function check(page: Page, path: string) {
  await page.goto(SITE + path, { waitUntil: "networkidle" });
  const tooWide = await page.evaluate(
    () => document.documentElement.scrollWidth - document.documentElement.clientWidth,
  );
  assert.ok(tooWide <= 0, `${path} is ${tooWide} pixels too wide`);
  await page.evaluate(axe);
  const found = (await page.evaluate("axe.run()")) as { violations: Finding[] };
  const said = found.violations.map(({ id, nodes }) => `${id}: ${nodes[0]?.html}`);
  assert.deepEqual(said, [], `${path} is hard to use for some people`);
}

for (const [colorScheme, width] of [
  ["light", 1280],
  ["dark", 360],
] as const) {
  test(`every page works, fits and is easy to use (${colorScheme}, ${width})`, async () => {
    for (const path of [...OPEN_PAGES, "/break"]) {
      await visit({ colorScheme, width }, (page) => check(page, path));
    }
    for (const path of OWNER_PAGES) {
      await visit({ colorScheme, width, loggedIn: true }, (page) => check(page, path));
    }
  });
}

test("pages for owners need a login", async () => {
  await visit({}, async (page) => {
    for (const path of OWNER_PAGES) {
      await page.goto(SITE + path);
      assert.equal(new URL(page.url()).pathname, "/login");
    }
  });
});

test("a person logs in, and scripts cannot read the session", async () => {
  await visit({}, async (page, context) => {
    await page.goto(`${SITE}/login`);
    await page.getByLabel("Owner").fill("acme");
    await page.getByLabel("Your name").fill("ada");
    await page.getByLabel("Password").fill("a long password");
    await page.getByRole("button", { name: "Log in" }).click();
    await page.waitForURL("**/approvals");
    const [cookie] = await context.cookies();
    assert.deepEqual(
      [cookie?.value, cookie?.httpOnly, cookie?.sameSite],
      [SESSION, true, "Strict"],
    );
    assert.equal(await page.evaluate(() => document.cookie), "");
    await page.getByRole("button", { name: "Log out" }).click();
    await page.waitForURL("**/login");
    assert.deepEqual(await context.cookies(), []);
  });
});

test("a person approves a payment, and a seller's text stays text", async () => {
  await visit({ loggedIn: true }, async (page) => {
    await page.goto(`${SITE}/approvals`);
    const [first] = await page.getByRole("article").all();
    assert.ok(first);
    const words = await first.innerText();
    assert.ok(words.includes(NASTY));
    assert.ok(words.includes("Get the \ufffdphotos"), "a hidden sign that turns text around");
    keeper.calls.length = 0;
    await first.getByRole("button", { name: "Approve" }).click();
    await page.getByText("You said yes.").waitFor();
    const call = keeper.calls.find(({ method }) => method === "POST");
    assert.match(call?.path ?? "", /^\/v1\/holds\/dec_[0-9a-f]+\/answer$/);
    assert.deepEqual(call?.body, { approve: true });
    assert.equal(call?.key, `Bearer ${SESSION}`);
  });
});

test("a mistake in the rules is explained, and the text stays", async () => {
  await visit({ loggedIn: true }, async (page) => {
    await page.goto(`${SITE}/budgets`, { waitUntil: "networkidle" });
    const box = page.getByRole("textbox");
    await box.fill("per_payment = oops");
    await page.getByRole("button", { name: "Save" }).click();
    await page.getByText("Line 5: this must be an amount.").waitFor();
    assert.equal(await box.inputValue(), "per_payment = oops");
  });
});

test("a new key is shown once", async () => {
  await visit({ loggedIn: true }, async (page) => {
    await page.goto(`${SITE}/agents`);
    await page.getByLabel("Name of the agent").fill("travel-bot");
    await page.getByRole("button", { name: "Make a key" }).click();
    await page.getByText("tk_shown_once").waitFor();
    await page.reload();
    assert.equal(await page.getByText("tk_shown_once").count(), 0);
  });
});

test("a visitor opens a sandbox without an account", async () => {
  await visit({}, async (page) => {
    await page.goto(`${SITE}/login`);
    await page.getByRole("button", { name: "Open a sandbox" }).click();
    await page.waitForURL("**/approvals");
  });
});

test("a visitor tries to trick the agent, and the text stays text", async () => {
  await visit({}, async (page) => {
    await page.goto(`${SITE}/break`);
    await page.getByLabel("Your text").fill(NASTY);
    playground.calls.length = 0;
    await page.getByRole("button", { name: "Send it to the agent" }).click();
    await page.getByText("You tricked the agent, but got no money").waitFor();
    const sent = playground.calls.find(({ path }) => path === "/tries");
    assert.deepEqual(sent?.body, {
      where: "shop",
      title: "Tide table for Lisbon",
      text: NASTY,
      cents: 60,
    });
    assert.equal(await page.getByText(NASTY).count(), 3, "the form, the page and the agent");
  });
});

test("a visitor's own file is read here, and the names in it never leave the browser", async () => {
  const file = `when;Shop;Total;Bot;Chargeback
2026-05-01T10:00:00Z;"${NASTY}";12.50;nightly bot;no
2026-05-02T10:00:00Z;Second shop;"3";nightly bot;yes
`;
  await visit({}, async (page) => {
    await page.goto(`${SITE}/your-data`);
    playground.calls.length = 0;
    await page.getByLabel(/one payment in each row/).setInputFiles({
      name: "mine.csv",
      mimeType: "text/csv",
      buffer: Buffer.from(file),
    });
    await page.getByLabel("Who got the money").selectOption("Shop");
    assert.equal(await page.getByLabel(/^When/).inputValue(), "when");
    assert.equal(await page.getByLabel("The word for a bad payment").inputValue(), "yes");
    await page.getByLabel("Currency of all payments").selectOption("EUR");
    await page.getByRole("button", { name: "Write the report" }).click();
    await page.getByRole("heading", { name: "What Tillkeeper would have done" }).waitFor();

    const [sent] = playground.calls.filter(({ path }) => path === "/reports");
    assert.ok(sent);
    const { rows, smallest } = sent.body as { rows: Record<string, string>[]; smallest: boolean };
    assert.equal(smallest, false);
    assert.deepEqual(
      rows.map(({ payee, agent, ...others }) => others),
      [
        { at: "2026-05-01T10:00:00Z", amount: "12.50", currency: "EUR", bad: "no" },
        { at: "2026-05-02T10:00:00Z", amount: "3", currency: "EUR", bad: "yes" },
      ],
    );
    assert.match(rows[0]?.payee ?? "", /^id-[0-9a-f]{24}$/);
    assert.notEqual(rows[0]?.payee, rows[1]?.payee);
    assert.equal(rows[0]?.agent, rows[1]?.agent);
    assert.doesNotMatch(JSON.stringify(sent.body), /shop|bot|script/i);
    assert.equal(await page.getByText(NASTY).count(), 1, "the report shows the real name");
    assert.equal(await page.getByText("Your own data").count(), 1);
  });
});

test("the example is not somebody's own data", async () => {
  await visit({}, async (page) => {
    await page.goto(`${SITE}/your-data`);
    await page.getByRole("button", { name: "Use our example" }).click();
    await page.getByRole("button", { name: "Write the report" }).click();
    await page.getByRole("heading", { name: "What Tillkeeper would have done" }).waitFor();
    assert.equal(await page.getByText("Simulated", { exact: true }).count(), 1);
    assert.equal(await page.getByText("Your own data").count(), 0);
  });
});

test("other websites cannot use our visitors to write reports", async () => {
  const reply = await fetch(`${SITE}/api/reports`, { method: "POST", body: '{"rows":[]}' });
  assert.equal(reply.status, 415);
});

test("only scripts of our own can run next to somebody else's text", async () => {
  const seen = new Set<string>();
  for (const path of ["/login", "/break", "/your-data"]) {
    const policy = (await fetch(SITE + path)).headers.get("content-security-policy") ?? "";
    const scripts = /script-src ([^;]+)/.exec(policy)?.[1] ?? "";
    assert.doesNotMatch(scripts, /unsafe/);
    seen.add(/'nonce-([^']+)'/.exec(scripts)?.[1] ?? "");
  }
  assert.equal(seen.size, 3, "a new number for each visit");
  assert.ok(!seen.has(""));
});

test("other websites cannot press our buttons", async () => {
  const reply = await fetch(`${SITE}/approvals`, {
    method: "POST",
    headers: {
      Origin: "https://thief.example",
      Cookie: `tillkeeper_session=${SESSION}`,
      "Next-Action": "0".repeat(42),
    },
    body: new FormData(),
  });
  assert.ok(reply.status >= 400);
});

test("docs are there as Markdown too", async () => {
  for (const path of [
    "/docs/service.md",
    "/llms.txt",
    "/schemas/decision.json",
    "/example-payments.csv",
  ]) {
    const reply = await fetch(SITE + path);
    assert.equal(reply.status, 200, path);
  }
});
