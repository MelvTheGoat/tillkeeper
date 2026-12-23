import type { Metadata } from "next";
import Link from "next/link";
import { Form } from "../../../components/Form.tsx";
import type { Agent, Stop } from "../../../lib/api.ts";
import { moment } from "../../../lib/format.ts";
import { ask } from "../../../lib/keeper.ts";
import { makeKey, revokeKey, setStop } from "../actions.ts";

export const metadata: Metadata = { title: "Agents and keys" };

export default async function Agents() {
  const [agents, stops] = await Promise.all([ask<Agent[]>("/v1/agents"), ask<Stop[]>("/v1/stops")]);
  const all = stops.some((stop) => stop.kind === "all");
  const stopped = (agent: string) => stops.some((s) => s.kind === "agent" && s.target === agent);
  return (
    <>
      <section className="stack">
        <h1>Agents and keys</h1>
        <Switch
          kind="all"
          target=""
          on={all}
          name={all ? "Let your agents pay again" : "Stop all payments now"}
        />
        {all && <p>All payments are stopped.</p>}
        {agents.map(({ agent, keys }) => (
          <article className="chart" key={agent}>
            <h2>{agent}</h2>
            <Switch
              kind="agent"
              target={agent}
              on={stopped(agent)}
              name={stopped(agent) ? "Let this agent pay again" : "Stop this agent"}
            />
            {keys.length === 0 && <p>It has no key, so it cannot ask for payments.</p>}
            {keys.map((key) => (
              <Form action={revokeKey} key={key.key_id}>
                <input type="hidden" name="key_id" value={key.key_id} />
                <p>
                  Key <code>{key.key_id}</code>, made by {key.made_by} on {moment(key.made_at)}{" "}
                  <button type="submit" className="link">
                    Revoke
                  </button>
                </p>
              </Form>
            ))}
          </article>
        ))}
      </section>
      <section className="stack">
        <h2>Add an agent</h2>
        <p>
          An agent needs a key to ask for payments. It cannot change limits or answer questions with
          it. You see the key once, because we keep only a code that cannot be turned back into it.{" "}
          <Link href="/docs/for-agents">How to connect an agent</Link>
        </p>
        <Form action={makeKey}>
          <label>
            Name of the agent
            <input name="agent" required maxLength={128} pattern="[A-Za-z0-9][A-Za-z0-9._:\-]*" />
          </label>
          <button type="submit" className="button">
            Make a key
          </button>
        </Form>
      </section>
      <section className="stack">
        <h2>Stopped payees</h2>
        {stops
          .filter((stop) => stop.kind === "payee")
          .map((stop) => (
            <div key={stop.target}>
              <code>{stop.target}</code>
              <Switch kind="payee" target={stop.target} on name="Allow it again" />
            </div>
          ))}
        <Form action={setStop}>
          <input type="hidden" name="kind" value="payee" />
          <input type="hidden" name="on" value="yes" />
          <label>
            Address of the payee
            <input name="target" required maxLength={256} />
          </label>
          <button type="submit" className="button quiet">
            Stop this payee
          </button>
        </Form>
      </section>
    </>
  );
}

function Switch({
  kind,
  target,
  on,
  name,
}: {
  kind: string;
  target: string;
  on: boolean;
  name: string;
}) {
  return (
    <Form action={setStop}>
      <input type="hidden" name="kind" value={kind} />
      <input type="hidden" name="target" value={target} />
      <input type="hidden" name="on" value={on ? "no" : "yes"} />
      <button type="submit" className="button quiet">
        {name}
      </button>
    </Form>
  );
}
