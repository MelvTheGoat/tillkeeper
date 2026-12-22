"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const PAGES = [
  ["/live", "Live"],
  ["/attack", "Attack it"],
  ["/break", "Break it"],
  ["/approvals", "Approvals"],
  ["/forecast", "Forecast"],
  ["/results", "Results"],
  ["/your-data", "Your data"],
  ["/docs", "Docs"],
] as const;

/** The menu. It marks the page that you are on. */
export function Nav() {
  const here = usePathname();
  return (
    <nav aria-label="Main">
      {PAGES.map(([path, name]) => (
        <Link key={path} href={path} aria-current={here.startsWith(path) ? "page" : undefined}>
          {name}
        </Link>
      ))}
    </nav>
  );
}
