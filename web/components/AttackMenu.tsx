"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { FIRST_ATTACK } from "../lib/links.ts";

export function AttackMenu({ menu }: { menu: { id: string; name: string }[] }) {
  const here = usePathname().split("/")[2] || FIRST_ATTACK;
  return (
    <nav aria-label="Attacks">
      <ul>
        {menu.map(({ id, name }) => (
          <li key={id}>
            <Link
              href={`/attack/${id}`}
              scroll={false}
              aria-current={here === id ? "page" : undefined}
            >
              {name}
            </Link>
          </li>
        ))}
      </ul>
    </nav>
  );
}
