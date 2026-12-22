import assert from "node:assert/strict";
import { existsSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { MENU, readPage, render, slugs } from "../lib/docs.ts";
import { SOURCE } from "../lib/links.ts";

const pages = slugs().map(readPage);
const html = new Map(pages.map((page) => [page.slug, page.html]));
const anchors = (slug: string) =>
  new Set([...(html.get(slug) ?? "").matchAll(/ id="([^"]+)"/g)].map(([, id]) => id));

test("every page in the menu exists", () => {
  for (const { pages } of MENU) for (const slug of pages) assert.ok(html.has(slug), slug);
});

test("every link inside the docs works", () => {
  let checked = 0;
  for (const [slug, text] of html) {
    for (const [, link] of text.matchAll(/ href="([^"]+)"/g)) {
      const [path, part] = (link ?? "").split("#");
      if (path?.startsWith(SOURCE)) {
        const file = decodeURI(path.slice(SOURCE.length))
          .replace(/^\/(blob|tree)\/main\//, "")
          .replace(/^\/actions\/workflows\//, ".github/workflows/");
        assert.ok(existsSync(join("..", file)), `${slug} links to ${file}`);
      } else if (path?.startsWith("/docs/") || path === "") {
        const to = path ? path.slice("/docs/".length) : slug;
        assert.ok(html.has(to), `${slug} links to ${to}`);
        if (part) assert.ok(anchors(to).has(part), `${slug} links to ${to}#${part}`);
      } else {
        assert.match(link ?? "", /^(https?:\/\/|\/)/, `${slug} links to ${link}`);
      }
      checked += 1;
    }
  }
  assert.ok(checked > 100);
});

test("no heading has the same address as another one", () => {
  for (const [slug, text] of html) {
    const ids = [...text.matchAll(/ id="([^"]+)"/g)].map(([, id]) => id);
    assert.equal(new Set(ids).size, ids.length, slug);
  }
});

test("HTML inside a page is left out", () => {
  const text = render("# Title\n\nHello <script>alert(1)</script> <!-- note --> there.\n", "x");
  assert.doesNotMatch(text, /<script|<!--/);
});
