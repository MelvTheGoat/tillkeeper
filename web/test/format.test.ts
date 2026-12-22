import assert from "node:assert/strict";
import { test } from "node:test";
import { dollars, duration, moment, percent, plain, shortAddress } from "../lib/format.ts";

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
  assert.equal(shortAddress(`0x${"ab".repeat(20)}`), "0xabababab...abababab");
  assert.equal(shortAddress("DE89370400440532013000"), "DE89370400440532013000");
});
