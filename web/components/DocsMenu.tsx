"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";

type Menu = { title: string; pages: { slug: string; title: string }[] }[];

export function DocsMenu({ menu }: { menu: Menu }) {
  const here = usePathname().replace(/\/$/, "");
  return (
    <nav aria-label="Docs">
      {menu.map(({ title, pages }) => (
        <div key={title}>
          <h2>{title}</h2>
          <ul>
            {pages.map((page) => (
              <li key={page.slug}>
                <Link
                  href={`/docs/${page.slug}`}
                  aria-current={here === `/docs/${page.slug}` ? "page" : undefined}
                >
                  {page.title}
                </Link>
              </li>
            ))}
          </ul>
        </div>
      ))}
    </nav>
  );
}
