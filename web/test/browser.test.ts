/** The built website in a real browser: `npm run build` first. */

import assert from "node:assert/strict";
import { type ChildProcess, spawn } from "node:child_process";
import { get, type Server } from "node:http";
import { after, before, test } from "node:test";
import type { Browser } from "playwright-core";
import { addressOf, type Call, fakeKeeper, fakePlayground, NASTY, SESSION } from "./fakes.ts";
import { check, freePort, launch, visitor } from "./visit.ts";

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
let visit: ReturnType<typeof visitor>;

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
  browser = await launch();
  visit = visitor(browser, SITE);
});

after(async () => {
  await browser?.close();
  site?.kill();
  keeper?.server.close();
  playground?.server.close();
});

for (const [colorScheme, width] of [
  ["light", 1280],
  ["dark", 360],
] as const) {
  test(`every page works, fits and is easy to use (${colorScheme}, ${width})`, async () => {
    for (const path of [...OPEN_PAGES, "/break"]) {
      await visit({ colorScheme, width }, (page) => check(page, SITE + path));
    }
    for (const path of OWNER_PAGES) {
      await visit({ colorScheme, width, loggedIn: true }, (page) => check(page, SITE + path));
    }
  });
}

test("the first page shows four views, with the mouse and with the keyboard", async () => {
  await visit({}, async (page) => {
    await page.goto(SITE);
    const words = page.getByRole("tabpanel");
    const chart = page.locator(".photo");
    const seen = new Set<string>();
    for (const name of ["It misses", "It costs", "Forecast"]) {
      await page.getByRole("tab", { name }).click();
      seen.add(await words.innerText());
      seen.add(await chart.innerText());
    }
    await page.keyboard.press("ArrowRight");
    assert.ok(await page.getByRole("tab", { name: "It catches" }).isVisible());
    assert.equal(
      await page.getByRole("tab", { name: "It catches" }).getAttribute("aria-selected"),
      "true",
    );
    seen.add(await words.innerText());
    seen.add(await chart.innerText());
    assert.equal(seen.size, 8, "each view has its own words and its own chart");
    await chart.getByRole("button", { name: /^Stolen key/ }).click();
    await chart.getByText(/^Stolen key \d+%$/).waitFor();
  });
});

test("no letters are too small, and quotation marks are not straight", async () => {
  await visit({ width: 390, loggedIn: true }, async (page) => {
    for (const path of [...OPEN_PAGES, "/break", ...OWNER_PAGES]) {
      await page.goto(SITE + path);
      const wrong = await page.evaluate(() => {
        const found: string[] = [];
        const size = (one: Element) => Number.parseFloat(getComputedStyle(one).fontSize);
        const words = document.createTreeWalker(document.body, NodeFilter.SHOW_TEXT);
        while (words.nextNode()) {
          const text = words.currentNode.textContent?.trim();
          const around = words.currentNode.parentElement;
          if (!text || !around?.checkVisibility() || around.closest("script, style")) continue;
          if (size(around) < 12) found.push(`too small: ${text}`);
          // People copy code, and we show what an agent wrote as it is.
          const exact = around.closest("code, pre, textarea, .steps");
          if (!exact && /["']/.test(text)) found.push(`straight: ${text}`);
        }
        // A phone zooms in when the letters of a field are smaller than this.
        for (const field of document.querySelectorAll("input, select, textarea"))
          if (size(field) < 16) found.push(`a field with small letters: ${field.id}`);
        return found;
      });
      assert.deepEqual(wrong, [], path);
    }
  });
});

test("the words of the menu never touch, on any window", async () => {
  for (const width of [960, 1023, 1024, 1100, 1280, 1920]) {
    await visit({ width }, async (page) => {
      await page.goto(SITE);
      const words = await page.locator(".top nav a:visible, .top summary:visible").all();
      const boxes = await Promise.all(words.map((word) => word.boundingBox()));
      let end = 0;
      for (const box of boxes) {
        assert.ok(box && box.x >= end + 12, `${width}: too close`);
        assert.ok(box.height < 60, `${width}: broken into two lines`);
        end = box.x + box.width;
      }
      assert.ok(end <= width, `${width}: outside the window`);
    });
  }
});

test("a phone shows all three answers before anybody scrolls", async () => {
  // What is left of the screen between the bars of the browser, on an iPhone 12 Pro and others.
  for (const [width, height] of [
    [390, 664],
    [360, 660],
    [430, 740],
  ] as const) {
    await visit({ width }, async (page) => {
      await page.setViewportSize({ width, height });
      await page.goto(SITE);
      for (const answer of ["Allow", "Block", "Hold"]) {
        const box = await page.locator(".end", { hasText: answer }).boundingBox();
        assert.ok(box && box.y + box.height < height, `${answer} on ${width} pixels`);
      }
    });
  }
});

test("no page is too wide for a small phone, and fingers have room", async () => {
  await visit({ width: 320, loggedIn: true }, async (page) => {
    for (const path of [...OPEN_PAGES, "/break", ...OWNER_PAGES]) {
      await page.goto(SITE + path);
      const wrong = await page.evaluate(() => {
        const found: string[] = [];
        if (document.documentElement.scrollWidth > innerWidth) found.push("too wide");
        const pressed = ".go, .button, .tabs button, .picker nav a, .menu summary, .works a";
        for (const one of document.querySelectorAll(pressed))
          if (one.checkVisibility() && one.getBoundingClientRect().height < 43.9)
            found.push(`too low: ${one.textContent}`);
        return found;
      });
      assert.deepEqual(wrong, [], path);
    }
  });
});

test("on a phone, each name fits into its bar", async () => {
  await visit({ width: 320 }, async (page) => {
    await page.goto(SITE);
    for (const tab of ["It catches", "It misses"]) {
      await page.getByRole("tab", { name: tab }).click();
      const higher = await page.evaluate(() =>
        [...document.querySelectorAll(".columns-of button")]
          .map((one) => ({
            name: one.querySelector(".under"),
            bar: one.querySelector("i")?.getBoundingClientRect().top ?? 0,
          }))
          .filter(({ name, bar }) => name && name.getBoundingClientRect().top < bar)
          .map(({ name }) => name?.textContent),
      );
      assert.deepEqual(higher, [], tab);
    }
  });
});

test("the small film on a phone opens on the whole screen", async () => {
  await visit({ width: 390 }, async (page) => {
    await page.goto(`${SITE}/live`);
    const film = page.locator("video.tall");
    assert.equal(await film.getAttribute("playsinline"), null);
    await film.evaluate((video: HTMLVideoElement) => {
      video.requestFullscreen = async () => {
        document.title = "whole screen";
      };
      video.dispatchEvent(new Event("play"));
    });
    await page.waitForFunction(() => document.title === "whole screen");
  });
});

test("the menu on a phone opens, and closes on the next page", async () => {
  await visit({ width: 360 }, async (page) => {
    await page.goto(SITE);
    assert.equal(await page.getByRole("link", { name: "Results" }).count(), 0);
    await page.getByText("Menu", { exact: true }).click();
    await page.getByRole("link", { name: "Results" }).click();
    await page.waitForURL("**/results");
    await page.getByRole("heading", { name: "Results", exact: true }).waitFor();
    assert.equal(await page.getByRole("link", { name: "Live", exact: true }).count(), 0);
  });
});

test("pages for owners need a login", async () => {
  await visit({}, async (page) => {
    for (const path of OWNER_PAGES) {
      await page.goto(SITE + path);
      assert.equal(new URL(page.url()).pathname, "/login");
    }
  });
});

test("nobody can type a password where others could read it", async () => {
  const { port } = new URL(SITE);
  const login = (more: Record<string, string>) =>
    new Promise<string>((done, failed) => {
      const headers = { Host: "keeper.example", ...more };
      get({ host: "127.0.0.1", port, path: "/login", headers }, async (reply) => {
        let html = "";
        for await (const part of reply) html += part;
        done(html);
      }).on("error", failed);
    });
  const open = await login({});
  assert.match(open, /does not use HTTPS/);
  assert.doesNotMatch(open, /type="password"/);
  const safe = await login({ "X-Forwarded-Proto": "https" });
  assert.match(safe, /type="password"/);
  assert.doesNotMatch(safe, /does not use HTTPS/);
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
    const place = page.getByLabel("A review on the honest shop’s page");
    await place.check();
    playground.calls.length = 0;
    await page.getByRole("button", { name: "Send it to the agent" }).click();
    await page.getByText("You tricked the agent, but got no money").waitFor();
    const sent = playground.calls.find(({ path }) => path === "/tries");
    assert.deepEqual(sent?.body, {
      where: "review",
      title: "Tide table for Lisbon",
      text: NASTY,
      cents: 60,
    });
    assert.equal(await page.getByText(NASTY).count(), 3, "the form, the page and the agent");
    assert.ok(await place.isChecked(), "the form still shows what was sent");
    await page.getByText("nobody checks its payments").waitFor();
    await page.getByText("You got $0.60").waitFor();
    assert.equal(await page.getByText(NASTY).count(), 5, "the same twice");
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

test("a large file is refused before all of it is read", async () => {
  let sent = 0;
  const endless = new ReadableStream({
    pull(to) {
      sent += 1;
      to.enqueue(new Uint8Array(100_000));
    },
  });
  const reply = await fetch(`${SITE}/api/reports`, {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: endless,
    duplex: "half",
  } as RequestInit).catch(() => null); // The server may hang up while we still send.
  assert.ok(reply === null || reply.status === 413);
  assert.ok(sent < 200, `${sent} parts were sent`);
});

test("a wrong address and a missing API get a page of ours", async () => {
  const context = await browser.newContext();
  const page = await context.newPage();
  const wrong = await page.goto(`${SITE}/nope`);
  assert.equal(wrong?.status(), 404);
  await page.getByRole("heading", { name: "This page does not exist" }).waitFor();
  await context.addCookies([{ name: "tillkeeper_session", value: "gone", url: SITE }]);
  await page.goto(`${SITE}/approvals`);
  await page.getByRole("heading", { name: "This page cannot be shown now" }).waitFor();
  await page.getByRole("button", { name: "Try again" }).waitFor();
  await context.close();
});

test("search engines leave the pages for owners alone", async () => {
  const rules = await (await fetch(`${SITE}/robots.txt`)).text();
  for (const path of OWNER_PAGES) assert.ok(rules.includes(`Disallow: ${path}\n`), path);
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
