import type { Metadata } from "next";
import { Form } from "../../components/Form.tsx";
import { logInWithForm } from "../(owner)/actions.ts";

export const metadata: Metadata = { title: "Log in" };
export const dynamic = "force-dynamic";

export default function LogIn() {
  return (
    <div className="wide login">
      <section className="stack">
        <h1>Log in to your own Tillkeeper</h1>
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
          <button type="submit" className="button">
            Log in
          </button>
        </Form>
      </section>
    </div>
  );
}
