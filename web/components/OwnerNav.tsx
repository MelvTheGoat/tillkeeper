"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

const PAGES = [
  ["/approvals", "Approvals"],
  ["/forecast", "Forecast"],
  ["/budgets", "Budgets"],
  ["/agents", "Agents and keys"],
] as const;

export function OwnerNav() {
  const here = usePathname();
  return (
    <nav aria-label="Your agents">
      {PAGES.map(([path, name]) => (
        <Link key={path} href={path} aria-current={here === path ? "page" : undefined}>
          {name}
        </Link>
      ))}
    </nav>
  );
}
