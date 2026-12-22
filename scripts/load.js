// Sends checks to the running service at fixed speeds, one speed after another. k6 runs it, an open
// tool for load tests: https://k6.io. `make load` starts it. See load_test.py for the result.

import { check } from "k6";
import exec from "k6/execution";
import http from "k6/http";
import { Counter, Trend } from "k6/metrics";

const plan = JSON.parse(open("/plan.json"));
const PAUSE = 3; // Seconds between two speeds, so that one does not slow down the next.

const steps = [{ name: "warm_up", rate: 50, seconds: 5 }].concat(
  plan.rates.map((rate) => ({ name: `at_${rate}`, rate, seconds: plan.seconds })),
);
const took = {};
const wrong = {};
const scenarios = {};
let start = 0;
for (const { name, rate, seconds } of steps) {
  took[name] = new Trend(`took_${name}`, true);
  wrong[name] = new Counter(`wrong_${name}`);
  scenarios[name] = {
    executor: "constant-arrival-rate",
    rate,
    duration: `${seconds}s`,
    startTime: `${start}s`,
    preAllocatedVUs: 50,
    maxVUs: plan.at_once,
    gracefulStop: "10s",
  };
  start += seconds + PAUSE;
}

export const options = { scenarios, summaryTrendStats: ["count", "med", "p(95)", "p(99)", "max"] };

export default function ask() {
  const caller = plan.callers[Math.floor(Math.random() * plan.callers.length)];
  const shop = Math.floor(Math.random() * 50) + 1;
  const body = Object.assign({}, caller.payment, {
    payee: `0x${shop.toString(16).padStart(40, "0")}`,
    resource: `https://shop-${shop}.example/report`,
    retry_key: `${exec.scenario.name}-${exec.scenario.iterationInTest}-${plan.run}`,
  });
  const reply = http.post(`${plan.core}/v1/checks`, JSON.stringify(body), {
    headers: Object.assign({ "Content-Type": "application/json" }, caller.headers),
  });
  const fine = check(reply, { allowed: (r) => r.status === 200 && r.json("decision") === "allow" });
  took[exec.scenario.name].add(reply.timings.duration);
  if (!fine) wrong[exec.scenario.name].add(1);
}

export function handleSummary({ metrics }) {
  const found = plan.rates.map((rate) => {
    const times = metrics[`took_at_${rate}`]?.values ?? {};
    return {
      asked_per_second: rate,
      answers: times.count ?? 0,
      wrong: metrics[`wrong_at_${rate}`]?.values.count ?? 0,
      half_ms: times.med,
      p95_ms: times["p(95)"],
      p99_ms: times["p(99)"],
      max_ms: times.max,
    };
  });
  return { stdout: JSON.stringify({ steps: found, all: metrics.http_reqs.values.count }) };
}
