"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { HAS_SERVER } from "../lib/plain.ts";

/** The address and name of each page, and if it needs a server. */
const PAGES = [
  ["/live", "Live"],
  ["/attack", "Attack it"],
  ["/break", "Break it", "server"],
  ["/approvals", "Approvals", "server"],
  ["/forecast", "Forecast", "server"],
  ["/results", "Results"],
  ["/your-data", "Your data", "server"],
  ["/docs", "Docs"],
] as const;

/** The menu. It marks the page that you are on. */
export function Nav() {
  const here = usePathname();
  return (
    <nav aria-label="Main">
      {PAGES.filter(([, , needs]) => HAS_SERVER || !needs).map(([path, name]) => (
        <Link key={path} href={path} aria-current={here.startsWith(path) ? "page" : undefined}>
          {name}
        </Link>
      ))}
    </nav>
  );
}
