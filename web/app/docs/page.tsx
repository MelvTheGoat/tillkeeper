import type { Metadata } from "next";
import Link from "next/link";
import { readPage, slugs } from "../../lib/docs.ts";
import { SOURCE } from "../../lib/links.ts";
import { BASE } from "../../lib/plain.ts";

export const metadata: Metadata = {
  title: "Docs",
  description: "How to start Tillkeeper, connect an agent to it, and run it, and how it works.",
};

export default function Docs() {
  const decisions = slugs().filter((slug) => slug.startsWith("decisions/"));
  return (
    <article className="text">
      <h1>Docs</h1>
      <p>
        For people, and for agents. Every page also exists as plain text: add <code>.md</code> to
        its address. <a href={`${BASE}/llms.txt`}>llms.txt</a> lists them for AI tools.
      </p>
      <h2>Good places to start</h2>
      <ul>
        <li>
          <Link href="/docs/service">Start it on your machine</Link>, with test money.
        </li>
        <li>
          <Link href="/docs/x402">Connect an agent that pays with x402</Link>.
        </li>
        <li>
          <Link href="/docs/for-agents">Let an agent ask by itself</Link>, over MCP, the command
          line or the API.
        </li>
        <li>
          <a href={`${SOURCE}/blob/main/schemas/openapi.json`}>The API as an OpenAPI file</a>.
        </li>
      </ul>
      <h2>Why it is built this way</h2>
      <ul>
        {decisions.map((slug) => (
          <li key={slug}>
            <Link href={`/docs/${slug}`}>{readPage(slug).title}</Link>
          </li>
        ))}
      </ul>
    </article>
  );
}
