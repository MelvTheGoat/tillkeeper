import type { Metadata } from "next";
import Link from "next/link";
import { Form } from "../../../components/Form.tsx";
import { RulesBox } from "../../../components/RulesBox.tsx";
import { Scroll } from "../../../components/Scroll.tsx";
import type { Agent, Budget, Policy } from "../../../lib/api.ts";
import { duration, money } from "../../../lib/format.ts";
import { ask } from "../../../lib/keeper.ts";
import { savePolicy } from "../actions.ts";

export const metadata: Metadata = { title: "Budgets" };

export default async function Budgets() {
  const [agents, policy] = await Promise.all([
    ask<Agent[]>("/v1/agents"),
    ask<Policy>("/v1/policy"),
  ]);
  const budgets = await Promise.all(
    agents.map(({ agent }) => ask<Budget>(`/v1/budget?agent=${encodeURIComponent(agent)}`)),
  );
  return (
    <>
      <section className="stack">
        <h1>Budgets</h1>
        <Scroll>
          <table>
            <thead>
              <tr>
                <th scope="col">Agent</th>
                <th scope="col">For one payment</th>
                <th scope="col">Left of each budget</th>
                <th scope="col">Most it could lose in 24 hours</th>
              </tr>
            </thead>
            <tbody>
              {budgets.map((budget) => (
                <tr key={budget.agent}>
                  <td className="tight">{budget.agent}</td>
                  <td>
                    {budget.per_payment ? money(budget.per_payment, budget.currency) : "no limit"}
                  </td>
                  <td className="roomy">
                    {budget.lines.map((line) => (
                      <div key={`${line.applies_to}-${line.window_hours}`}>
                        {money(line.left, budget.currency)} of {money(line.limit, budget.currency)}{" "}
                        for {duration(line.window_hours * 3600)}
                        {line.applies_to === "owner" && ", with all your agents"}
                        {line.applies_to === "parent_agent" && ", with its parent"}
                      </div>
                    ))}
                  </td>
                  <td>{money(budget.most_it_could_lose_in_24_hours, budget.currency)}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </Scroll>
      </section>
      <section className="stack">
        <h2>Your rules</h2>
        <p>
          This text sets every limit. A budget always looks back from now, so nothing resets at
          midnight. Only a person who has logged in can change it, never an agent.{" "}
          <Link href="/docs/contracts">What each line means</Link>
        </p>
        <Form action={savePolicy}>
          <RulesBox key={policy.version} version={policy.version} text={policy.text.trim()} />
          <button type="submit" className="button">
            Save
          </button>
        </Form>
      </section>
    </>
  );
}
