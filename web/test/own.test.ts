/** Reading a visitor's file, and hiding who is in it. */

import assert from "node:assert/strict";
import { readFileSync } from "node:fs";
import { join } from "node:path";
import { test } from "node:test";
import { CannotRead, guess, guessBad, hide, readTable, valuesOf, withNames } from "../lib/own.ts";

test("CSV with quotes, other separators and all kinds of line ends", () => {
  const text = '\uFEFFid;name;note\r\n1;"a;b ""c""";"two\r\nlines"\r\n\r\n2;d;\n3;"";e';
  assert.deepEqual(readTable(text, "x.csv"), {
    columns: ["id", "name", "note"],
    rows: [
      { id: "1", name: 'a;b "c"', note: "two\r\nlines" },
      { id: "2", name: "d", note: "" },
      { id: "3", name: "", note: "e" },
    ],
  });
});

test("JSON lines", () => {
  const { columns, rows } = readTable('{"a":1,"b":null}\n\n{"a":true,"c":"x"}\n', "x.JSONL");
  assert.deepEqual(columns, ["a", "b", "c"]);
  assert.deepEqual(rows, [
    { a: "1", b: "" },
    { a: "true", c: "x" },
  ]);
});

test("a file that cannot be read is explained", () => {
  const cases: [string, string, RegExp][] = [
    ["", "x.csv", /names of at least three/],
    ["a,b,c\n", "x.csv", /no payments/],
    ["a,b,a\n1,2,3", "x.csv", /same name/],
    ['a,b,c\n1,"2,3', "x.csv", /never ends/],
    ["{}\n[1]", "x.jsonl", /Line 2/],
    ["{", "x.jsonl", /Line 1/],
    [`a,b,c\n${"1,2,3\n".repeat(10_001)}`, "x.csv", /more than 10,000/],
  ];
  for (const [text, name, message] of cases) {
    assert.throws(
      () => readTable(text, name),
      (error) => error instanceof CannotRead && message.test(error.message),
    );
  }
});

test("the names of columns tell what is in them", () => {
  assert.deepEqual(guess(["Created (UTC)", "Merchant ID", "Total amount", "Disputed", "x"]), {
    at: "",
    payee: "Merchant ID",
    amount: "Total amount",
    currency: "",
    agent: "",
    bad: "Disputed",
  });
  const example = readFileSync(join(import.meta.dirname, "../../examples/payments.csv"), "utf8");
  const table = readTable(example, "payments.csv");
  const choice = guess(table.columns);
  assert.deepEqual(Object.values(choice), [
    "date",
    "merchant",
    "amount",
    "currency",
    "agent",
    "disputed",
  ]);
  assert.equal(guessBad(valuesOf(table, "disputed")), "yes");
  assert.deepEqual(valuesOf({ columns: ["n"], rows: many(51) }, "n"), []);
});

const many = (count: number) => Array.from({ length: count }, (_, n) => ({ n: String(n) }));

test("only the chosen columns are sent, under other names", async () => {
  const table = {
    columns: ["t", "who", "sum", "mail"],
    rows: [
      { t: "1777000000", who: "Ann", sum: "5", mail: "ann@example.com" },
      { t: "1777000000000", who: "Ben", sum: "6", mail: "" },
      { t: "yesterday", who: " Ann ", sum: "7", mail: "" },
      { t: "", who: "", sum: "", mail: "" },
    ],
  };
  const choice = { at: "t", payee: "who", amount: "sum", currency: "", agent: "", bad: "" };
  const { rows, names } = await hide(table, choice, { currency: "USD", bad: "" });
  assert.deepEqual(
    rows.map((row) => row.at),
    ["2026-04-24T03:06:40.000Z", "2026-04-24T03:06:40.000Z", "yesterday", ""],
  );
  assert.deepEqual(Object.keys(rows[0] ?? {}), ["at", "payee", "amount", "currency"]);
  assert.equal(rows[0]?.payee, rows[2]?.payee);
  assert.notEqual(rows[0]?.payee, rows[1]?.payee);
  assert.equal(rows[3]?.payee, "");
  assert.deepEqual([...names.values()], ["Ann", "Ben"]);

  const again = await hide(table, choice, { currency: "USD", bad: "" });
  assert.notEqual(again.rows[0]?.payee, rows[0]?.payee, "a new key for each report");
});

test("the report gets the real names back", () => {
  const report = JSON.parse(readFileSync(join(import.meta.dirname, "report.json"), "utf8"));
  const [example] = report.examples;
  const shown = withNames(report, new Map([[example.payee, "The Shop"]]));
  assert.equal(shown.examples[0]?.payee, "The Shop");
  assert.equal(shown.examples[0]?.agent, example.agent, "a name that we do not know stays");
});
