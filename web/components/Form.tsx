"use client";

import { type ReactNode, useActionState } from "react";
import type { Said } from "../app/(owner)/actions.ts";
import { Scroll } from "./Scroll.tsx";

type Props = {
  action: (before: Said, form: FormData) => Promise<Said>;
  children: ReactNode;
  className?: string;
};

/** A form that says what happened after it was sent. */
export function Form({ action, children, className }: Props) {
  const [said, send, busy] = useActionState(action, null);
  return (
    <form action={send} className={className ?? "stack"}>
      <fieldset className="plain" disabled={busy}>
        {children}
      </fieldset>
      <div aria-live="polite">
        {said && <p className={said.ok ? "said" : "said problem"}>{said.text}</p>}
        {said?.key && <Scroll code>{said.key}</Scroll>}
      </div>
    </form>
  );
}
