import assert from "node:assert/strict";
import { test } from "node:test";
import { chart, readAttacks, readCharts, readStories } from "../lib/results.ts";
import { SIZES } from "../lib/runs.ts";

test("every chart says what kind of numbers it has", () => {
  const charts = readCharts();
  assert.ok(charts.length > 5);
  for (const one of charts) {
    assert.ok(["benchmark", "simulated", "test-chain"].includes(one.kind), one.id);
    for (const row of one.rows) assert.equal(row.values.length, one.series.length, one.id);
  }
});

test("the home page finds its numbers", () => {
  const charts = readCharts();
  assert.equal(chart(charts, "benchmark").rows.length >= 3, true);
  const parts = chart(charts, "parts").rows.at(-1);
  assert.ok((parts?.values[0]?.value ?? 0) > (parts?.values[1]?.value ?? 1));
});

test("the home page has its example from a saved run", () => {
  const story = readStories().find((one) => one.scene === "hijacked_agent");
  assert.ok(story?.runs.some((run) => run.steps.some((s) => s.what === "buy" && s.answer)));
});

test("every simulated attack has runs in every size", () => {
  const attacks = readAttacks();
  assert.equal(attacks.length, 12);
  for (const attack of attacks) {
    for (const size of SIZES) assert.ok(attack.sizes[size].runs.length > 0, `${attack.id} ${size}`);
  }
});
