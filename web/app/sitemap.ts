import type { MetadataRoute } from "next";
import { slugs } from "../lib/docs.ts";
import { readAttacks } from "../lib/results.ts";
import { SITE } from "../lib/site.ts";

export const dynamic = "force-static";

/** The pages that search engines should know. It is empty if we do not know our own address. */
export default function sitemap(): MetadataRoute.Sitemap {
  const pages = [
    "",
    "live/",
    "attack/",
    ...readAttacks().map(({ id }) => `attack/${id}/`),
    "results/",
    "docs/",
    ...slugs().map((slug) => `docs/${slug}/`),
  ];
  return SITE ? pages.map((page) => ({ url: new URL(page, SITE).href })) : [];
}
