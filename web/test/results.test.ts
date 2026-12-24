import assert from "node:assert/strict";
import { test } from "node:test";
import { readAttacks, readCharts } from "../lib/results.ts";
import { SIZES } from "../lib/runs.ts";

test("every chart says what kind of numbers it has", () => {
  const charts = readCharts();
  assert.ok(charts.length > 5);
  for (const one of charts) {
    assert.ok(["benchmark", "simulated", "test-chain"].includes(one.kind), one.id);
    for (const row of one.rows) assert.equal(row.values.length, one.series.length, one.id);
  }
});

test("every simulated attack has runs in every size", () => {
  const attacks = readAttacks();
  assert.equal(attacks.length, 12);
  for (const attack of attacks) {
    for (const size of SIZES) assert.ok(attack.sizes[size].runs.length > 0, `${attack.id} ${size}`);
  }
});
