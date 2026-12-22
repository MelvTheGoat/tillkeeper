import type { ReactNode } from "react";
import { DocsMenu } from "../../components/DocsMenu.tsx";
import { MENU, readPage } from "../../lib/docs.ts";

export default function DocsLayout({ children }: { children: ReactNode }) {
  const menu = MENU.map(({ title, pages }) => ({
    title,
    pages: pages.map((slug) => ({ slug, title: readPage(slug).title })),
  }));
  return (
    <div className="wide docs">
      <DocsMenu menu={menu} />
      <div>{children}</div>
    </div>
  );
}
