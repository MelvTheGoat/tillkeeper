import assert from "node:assert/strict";
import { test } from "node:test";
import {
  curly,
  curlyPage,
  day,
  dollars,
  duration,
  grouped,
  moment,
  percent,
  plain,
  shortAddress,
} from "../lib/format.ts";

test("a share has no more digits than we know", () => {
  assert.equal(percent(0.4037), "40%");
  assert.equal(percent(0.0204), "2.0%");
  assert.equal(percent(0), "0%");
  assert.equal(percent(1), "100%");
});

test("small amounts keep the digits that matter", () => {
  assert.equal(dollars(1234.4), "$1,234");
  assert.equal(dollars(0.45), "$0.45");
  assert.equal(dollars(0.0125), "$0.013");
  assert.equal(dollars(0.00005), "$0.0001");
  assert.equal(dollars(0.00001), "$0.0001 or less");
  assert.equal(dollars(0), "$0.00");
  assert.equal(dollars(-0.5), "-$0.50");
});

test("a length of time is in its largest unit", () => {
  assert.equal(duration(1), "1 second");
  assert.equal(duration(90), "2 minutes");
  assert.equal(duration(86_400), "1 day");
});

test("a time says its zone", () => {
  assert.equal(moment("2026-12-22T09:05:00Z"), "22 Dec, 09:05 UTC");
});

test("characters that hide or turn text around become visible", () => {
  assert.equal(plain("pay\u202egnp.exe"), "pay\ufffdgnp.exe");
  assert.equal(plain("zero\u200bwidth"), "zero\ufffdwidth");
  assert.equal(plain("two\nlines, é, 東京, 🙂"), "two\nlines, é, 東京, 🙂");
});

test("only wallet addresses are cut", () => {
  assert.equal(shortAddress(`0x${"ab".repeat(20)}`), "0xabababab…abababab");
  assert.equal(shortAddress("DE89370400440532013000"), "DE89370400440532013000");
});

test("quotation marks look like in a printed text, and code stays as it is", () => {
  assert.equal(curly(`An agent's "quote" isn't 'text'.`), "An agent’s “quote” isn’t ‘text’.");
  assert.equal(
    curlyPage(
      '<p title="x">&quot;<b>No</b>&quot; is an agent&#39;s <code>&quot;no&quot;</code>.</p>',
    ),
    '<p title="x">“<b>No</b>” is an agent’s <code>&quot;no&quot;</code>.</p>',
  );
  assert.equal(curlyPage("<li><em>it</em>'s</li>"), "<li><em>it</em>’s</li>");
});

test("large amounts have commas, and a day is one word", () => {
  assert.deepEqual(["1400.50", "12.5", "1234567", "-1000.00"].map(grouped), [
    "1,400.50",
    "12.5",
    "1,234,567",
    "-1,000.00",
  ]);
  assert.equal(day("2026-01-09T19:39:02Z"), "9\u{a0}Jan\u{a0}2026");
});
