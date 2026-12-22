import type { ReactNode } from "react";

/** Something wide that scrolls by itself. People without a mouse can reach it with the Tab key. */
export function Scroll({ children, code }: { children: ReactNode; code?: boolean }) {
  return code ? (
    // biome-ignore lint/a11y/noNoninteractiveTabindex: it scrolls
    <pre tabIndex={0}>
      <code>{children}</code>
    </pre>
  ) : (
    // biome-ignore lint/a11y/noNoninteractiveTabindex: it scrolls
    <div className="scroll" tabIndex={0}>
      {children}
    </div>
  );
}
