import type { Metadata } from "next";
import { Form } from "../../components/Form.tsx";
import { hasPlayground } from "../../lib/playground.ts";
import { enterSandbox, logInWithForm } from "../(owner)/actions.ts";

export const metadata: Metadata = {
  title: "Log in",
  description: "For owners of agents: answer held payments, set budgets and make keys.",
};
export const dynamic = "force-dynamic";

export default function LogIn() {
  const Title = hasPlayground() ? "h2" : "h1";
  return (
    <div className="wide login">
      {hasPlayground() && (
        <section className="stack">
          <h1>Try it as an owner</h1>
          <p className="lead">
            You get a made-up agent that spends test money. It asks you before the odd payments. See
            what it will spend, and change its limits.
          </p>
          <Form action={enterSandbox}>
            <button type="submit" className="button">
              Open a sandbox
            </button>
          </Form>
          <p className="small soft">
            No account and no email. The sandbox closes after 12 hours. Nobody else sees it.
          </p>
        </section>
      )}
      <section className="stack">
        <Title>Log in to your own Tillkeeper</Title>
        <Form action={logInWithForm}>
          <label>
            Owner
            <input name="owner" autoComplete="organization" required maxLength={128} />
          </label>
          <label>
            Your name
            <input name="name" autoComplete="username" required maxLength={128} />
          </label>
          <label>
            Password
            <input
              name="password"
              type="password"
              autoComplete="current-password"
              required
              maxLength={256}
            />
          </label>
          <button type="submit" className={hasPlayground() ? "button quiet" : "button"}>
            Log in
          </button>
        </Form>
      </section>
    </div>
  );
}
