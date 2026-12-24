/** The website as plain files: `npm run plain` first. */

import assert from "node:assert/strict";
import { existsSync, readdirSync, readFileSync, statSync } from "node:fs";
import { createServer, type Server } from "node:http";
import { extname, join } from "node:path";
import { after, before, test } from "node:test";
import { addressOf } from "./fakes.ts";
import { check, launch, visitor } from "./visit.ts";

const OUT = "out";
const FOLDER = "/tillkeeper";
/** What the Makefile gives as SITE_ADDRESS, and the folder. */
const SITE = `https://tillkeeper.example${FOLDER}`;
const TYPES: Record<string, string> = {
  ".css": "text/css",
  ".html": "text/html; charset=utf-8",
  ".js": "text/javascript",
  ".jpg": "image/jpeg",
  ".mp4": "video/mp4",
  ".svg": "image/svg+xml",
  ".webp": "image/webp",
  ".woff2": "font/woff2",
};

/** Find the file for an address, like GitHub Pages does. */
function fileFor(address: string): string | null {
  if (!address.startsWith(`${FOLDER}/`)) return null;
  const path = join(OUT, decodeURIComponent(address.slice(FOLDER.length)));
  const file = address.endsWith("/") ? join(path, "index.html") : path;
  return existsSync(file) && statSync(file).isFile() ? file : null;
}

const files = readdirSync(OUT, { recursive: true, encoding: "utf8" });
const pages = files.filter((file) => file.endsWith("index.html"));

let server: Server;

before(async () => {
  server = createServer((request, reply) => {
    const found = fileFor(new URL(request.url ?? "", "http://here").pathname);
    const file = found ?? join(OUT, "404.html");
    reply.writeHead(found ? 200 : 404, { "Content-Type": TYPES[extname(file)] ?? "text/plain" });
    reply.end(readFileSync(file));
  });
  await new Promise<void>((done) => server.listen(0, "127.0.0.1", done));
});

after(() => server?.close());

test("every link on every page leads somewhere", () => {
  assert.ok(pages.length > 60);
  let checked = 0;
  for (const page of pages) {
    const html = readFileSync(join(OUT, page), "utf8").replaceAll(
      /<link rel="preconnect"[^>]*>/g,
      "",
    );
    for (const [, link] of html.matchAll(/ (?:href|src|poster)="(\/[^"]*)"/g)) {
      const [address = "", part] = (link ?? "").split("#");
      const file = fileFor(address.replace(/\?.*$/, "")) ?? fileFor(`${address}/`);
      assert.ok(file, `${page} links to ${link}`);
      if (part) assert.ok(readFileSync(file, "utf8").includes(`id="${part}"`), `${page}: ${link}`);
      checked += 1;
    }
  }
  assert.ok(checked > 1000);
});

test("every page says what it is, and where", () => {
  const seen = new Set<string>();
  for (const page of pages) {
    const html = readFileSync(join(OUT, page), "utf8");
    const find = (pattern: RegExp) => pattern.exec(html)?.[1] ?? "";
    const name = page.replace(/index\.html$/, "");
    if (name.startsWith("_not-found") || name.startsWith("404")) continue;
    assert.equal(find(/<link rel="canonical" href="([^"]*)"/), `${SITE}/${name}`);
    const picture = find(/<meta property="og:image" content="([^"]*)"/);
    assert.ok(picture.startsWith(`${SITE}/`) && existsSync(join(OUT, picture.slice(SITE.length))));
    const about = find(/<meta name="description" content="([^"]*)"/);
    assert.ok(about.length > 30 && !seen.has(about), `${page} says about itself: ${about}`);
    seen.add(about);
  }
  const map = readFileSync(join(OUT, "sitemap.xml"), "utf8");
  for (const [, address] of map.matchAll(/<loc>([^<]*)<\/loc>/g)) {
    assert.ok(existsSync(join(OUT, (address ?? "").slice(SITE.length), "index.html")), address);
  }
});

test("a wrong address gets a page of ours", async () => {
  const browser = await launch();
  const page = await browser.newPage();
  const reply = await page.goto(`${addressOf(server)}${FOLDER}/break`);
  assert.equal(reply?.status(), 404);
  await page.getByRole("heading", { name: "This page does not exist" }).waitFor();
  await page.getByRole("link", { name: "Go to the first page" }).click();
  await page.waitForURL(`**${FOLDER}/`);
  await browser.close();
});

test("nothing that needs a server is here", () => {
  for (const name of ["break", "login", "approvals", "forecast", "budgets", "agents"]) {
    assert.ok(!existsSync(join(OUT, name)), name);
  }
  // Nobody can send a file here, so the page must not ask for one.
  assert.doesNotMatch(readFileSync(join(OUT, "your-data/index.html"), "utf8"), /<(input|form)/);
});

test("every kind of page works, fits and is easy to use", async () => {
  const site = addressOf(server) + FOLDER;
  const browser = await launch();
  try {
    const visit = visitor(browser, site);
    for (const [colorScheme, width] of [
      ["light", 1280],
      ["dark", 360],
    ] as const) {
      for (const path of [
        "/",
        "/live/",
        "/attack/",
        "/results/",
        "/your-data/",
        "/docs/",
        "/docs/service/",
      ]) {
        await visit({ colorScheme, width }, (page) => check(page, site + path));
      }
    }
    await visit({}, async (page) => {
      await page.goto(`${site}/`, { waitUntil: "networkidle" });
      const menu = page.getByRole("navigation", { name: "Main" });
      assert.deepEqual(await menu.getByRole("link").allInnerTexts(), [
        "Live",
        "Results",
        "Your data",
        "Docs",
        "GitHub",
        "Attack it",
      ]);
      await menu.getByRole("link", { name: "Attack it" }).click();
      await page.waitForURL("**/tillkeeper/attack/");
      await page.getByRole("link", { name: "Creeping price" }).click();
      await page.waitForURL("**/tillkeeper/attack/creeping_price/");
      assert.equal(await page.locator('nav [aria-current="page"]:visible').count(), 2);
      await menu.getByRole("link", { name: "Docs" }).click();
      await page.getByRole("link", { name: "Glossary" }).first().click();
      await page.waitForURL("**/tillkeeper/docs/glossary/");
      assert.equal(await page.locator('nav [aria-current="page"]:visible').count(), 2);
    });
  } finally {
    await browser.close();
  }
});

test("the browser loads only our own files", () => {
  for (const page of pages) {
    const html = readFileSync(join(OUT, page), "utf8");
    assert.match(html, /<meta http-equiv="Content-Security-Policy" content="default-src/i, page);
  }
});
