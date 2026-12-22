"use client";

import { useState } from "react";

/** The owner's rules. What a person typed stays there if the service refuses it. */
export function RulesBox({ version, text }: { version: number; text: string }) {
  const [typed, setTyped] = useState(text);
  return (
    <label>
      Version {version}
      <textarea
        name="text"
        rows={28}
        spellCheck={false}
        maxLength={200_000}
        value={typed}
        onChange={(event) => setTyped(event.target.value)}
      />
    </label>
  );
}
