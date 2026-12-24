/** The first page says only what the results say. */

import assert from "node:assert/strict";
import { test } from "node:test";
import { example, reason, timesUsual, views } from "../lib/home.ts";
import { readCharts, readExamples } from "../lib/results.ts";

const all = views(readCharts());
const seen = (id: string) => all.find((one) => one.id === id);

test("every view has a chart that fits, and says where its numbers come from", () => {
  assert.deepEqual(
    all.map(({ tab }) => tab),
    ["It catches", "It misses", "It costs", "Forecast"],
  );
  for (const { id, bars, first, most, about, title, text } of all) {
    assert.ok(bars[first], id);
    assert.ok(
      bars.every(({ value }) => value <= most),
      id,
    );
    assert.match(about, /simulated|benchmark/i, id);
    assert.doesNotMatch(`${title} ${text}`, /NaN|undefined|--/, id);
  }
});

test("what it catches and what it misses add up", () => {
  const caught = Number(/(\d+)% of the attacks/.exec(seen("catches")?.text ?? "")?.[1]);
  const missed = Number(/^(\d+)%/.exec(seen("misses")?.title ?? "")?.[1]);
  assert.equal(caught + missed, 100);
});

test("we say that small payments cost more than they save", () => {
  const bars = seen("costs")?.bars ?? [];
  assert.ok(bars.some(({ value }) => value < 0));
  assert.ok(bars.every(({ value, says }) => says.includes(value < 0 ? "costs" : "saves")));
});

test("the three cards show the payments that their words are about", () => {
  const examples = readExamples();
  const [allowed, held, blocked] = (["allow", "hold", "block"] as const).map((answer) =>
    example(examples, answer),
  );
  assert.ok(allowed && held && blocked);
  assert.match(allowed.task, /weather in Lisbon/);
  assert.match(held.task, /olive oil/);
  assert.match(blocked.task, /high water in Porto/);
  assert.equal(allowed.reasons[0]?.code, "within_limits");
  const times = (Number(held.asks) / Number(held.quote)).toFixed(1);
  assert.equal(reason(held, "price_above_quote"), `Price is ${times} times the quote.`);
  assert.equal(
    reason(blocked, "new_payees_limit"),
    "Agents may spend 0.10 a day on payees that nobody has approved.",
  );
  assert.ok(timesUsual(blocked) > 1);
});
