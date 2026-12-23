import type { Metadata } from "next";
import { readPage, slugs } from "../../../lib/docs.ts";
import { SOURCE } from "../../../lib/links.ts";
import { BASE } from "../../../lib/plain.ts";
import { SITE } from "../../../lib/site.ts";

type Props = { params: Promise<{ slug: string[] }> };

export const dynamicParams = false;

export function generateStaticParams() {
  return slugs().map((slug) => ({ slug: slug.split("/") }));
}

export async function generateMetadata({ params }: Props): Promise<Metadata> {
  const slug = (await params).slug.join("/");
  const { title, about } = readPage(slug);
  return {
    title,
    description: about,
    alternates: {
      canonical: SITE && "./",
      types: { "text/markdown": `${BASE}/docs/${slug}.md` },
    },
  };
}

export default async function DocsPage({ params }: Props) {
  const slug = (await params).slug.join("/");
  const page = readPage(slug);
  return (
    <article className="text">
      <h1>{page.title}</h1>
      <p className="small soft">
        <a href={`${BASE}/docs/${slug}.md`}>This page as plain text</a>, for AI tools.{" "}
        <a href={`${SOURCE}/blob/main/docs/${slug}.md`}>Its source</a>
      </p>
      {/* biome-ignore lint/security/noDangerouslySetInnerHtml: our own docs, never a visitor's text */}
      <div className="text" dangerouslySetInnerHTML={{ __html: page.html }} />
    </article>
  );
}
