import { SITE } from "../../lib/site.ts";

export const dynamic = "force-static";

const NOT_FOR_THEM = ["/approvals", "/forecast", "/budgets", "/agents", "/api/"];

/** For search engines. They cannot log in, so the pages for owners would only waste their time. */
export function GET() {
  const lines = ["User-Agent: *", ...NOT_FOR_THEM.map((path) => `Disallow: ${path}`)];
  if (SITE) lines.push(`Sitemap: ${new URL("sitemap.xml", SITE).href}`);
  return new Response(`${lines.join("\n")}\n`, { headers: { "Content-Type": "text/plain" } });
}
