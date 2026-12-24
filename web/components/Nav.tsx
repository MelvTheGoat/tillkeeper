"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { SOURCE } from "../lib/links.ts";
import { HAS_SERVER } from "../lib/plain.ts";

/** The address and name of each page in the middle, and if it needs a server. */
const PAGES = [
  ["/live", "Live"],
  ["/break", "Break it", "server"],
  ["/results", "Results"],
  ["/your-data", "Your data"],
  ["/docs", "Docs"],
] as const;

/** The pages of people who own agents. */
const OWN = ["/approvals", "/forecast", "/budgets", "/agents", "/login"];

/** The menu, once in a row and once behind a button for phones. The style shows one of them. */
export function Nav() {
  const here = usePathname();
  return (
    <>
      <nav aria-label="Main">
        <Pages here={here} />
      </nav>
      {/* With a new key it closes after each step to another page. It also works without scripts. */}
      <details className="menu" key={here}>
        <summary>Menu</summary>
        <nav aria-label="Menu">
          <Pages here={here} />
        </nav>
      </details>
    </>
  );
}

function Pages({ here }: { here: string }) {
  const at = (path: string) => (here.startsWith(path) ? "page" : undefined);
  return (
    <>
      <div>
        {PAGES.filter(([, , needs]) => HAS_SERVER || !needs).map(([path, name]) => (
          <Link key={path} href={path} aria-current={at(path)}>
            {name}
          </Link>
        ))}
      </div>
      <div>
        {HAS_SERVER && (
          <Link
            href="/approvals"
            aria-current={OWN.some((path) => here.startsWith(path)) ? "page" : undefined}
          >
            Your agents
          </Link>
        )}
        <a href={SOURCE}>GitHub</a>
        <Link className="pill" href="/attack" aria-current={at("/attack")}>
          Attack it
        </Link>
      </div>
    </>
  );
}
