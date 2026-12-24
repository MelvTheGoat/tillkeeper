import { readdirSync, readFileSync } from "node:fs";
import { join } from "node:path";
import { Marked, type Tokens } from "marked";
import { curly, curlyPage } from "./format.ts";
import { SOURCE } from "./links.ts";
import { BASE } from "./plain.ts";

const ROOT = join(process.cwd(), "..");
const DOCS = join(ROOT, "docs");

/** The pages in the menu, by what somebody wants to do. Every other page is listed below them. */
export const MENU: { title: string; pages: string[] }[] = [
  { title: "Start", pages: ["service", "x402", "for-agents", "other-payments", "contracts"] },
  { title: "What it does", pages: ["holds", "forecast", "models", "learning"] },
  {
    title: "Does it work?",
    pages: [
      "check-it-yourself",
      "results",
      "bring-your-own-data",
      "benchmarks",
      "live-agents",
      "simulator",
      "data",
    ],
  },
  {
    title: "Run it",
    pages: ["operations", "runbook", "cost", "website", "privacy", "architecture", "threat-model"],
  },
  { title: "Look things up", pages: ["glossary", "sources", "alternatives"] },
];

type Page = { slug: string; title: string; about: string; html: string };

/** Return every page, such as `service` or `decisions/0004-approval-token`. */
export function slugs(): string[] {
  const names = (folder: string) =>
    readdirSync(join(DOCS, folder)).filter((name) => name.endsWith(".md"));
  const decisions = names("decisions").map((name) => `decisions/${name}`);
  return [...names("."), ...decisions].map((name) => name.replace(/\.md$/, "")).sort();
}

/** Read a page and turn it into HTML. Our docs are the only input, never a visitor's text. */
export function readPage(slug: string): Page {
  const text = readFileSync(join(DOCS, `${slug}.md`), "utf8");
  const title = curly(/^# (.+)$/m.exec(text)?.[1] ?? slug);
  return { slug, title, about: curly(aboutOf(text)), html: render(text, slug) };
}

/** The first sentences of a page, for search engines. They show about 160 characters. */
export function aboutOf(text: string): string {
  const first = text.split(/\n\n+/).find((part) => /^(?!Date: )[A-Za-z[*`]/.test(part)) ?? "";
  const words = first
    .replace(/\[([^\]]+)\]\([^)]*\)/g, "$1")
    .replace(/[*`]/g, "")
    .replace(/\s+/g, " ");
  let about = "";
  for (const sentence of words.match(/.+?[.:?](?= |$)/g) ?? [words]) {
    if (about && about.length + sentence.length > 160) break;
    about += sentence;
  }
  return about.replace(/:$/, ".");
}

/** Turn the text of a page into HTML. The title is left out, because the page shows it itself. */
export function render(text: string, slug: string): string {
  const seen = new Map<string, number>();
  const marked = new Marked({
    gfm: true,
    renderer: {
      heading({ tokens, depth }: Tokens.Heading): string {
        const words = this.parser.parseInline(tokens);
        return `<h${depth} id="${anchor(words, seen)}">${words}</h${depth}>\n`;
      },
      link({ href, tokens }: Tokens.Link): string {
        return `<a href="${escaped(inFolder(target(href, slug)))}">${this.parser.parseInline(tokens)}</a>`;
      },
      html: () => "", // Only our own notes to the scripts, such as `<!-- table: summary -->`.
    },
    hooks: {
      postprocess: (html: string) =>
        curlyPage(html)
          // A tabindex lets people without a mouse scroll it.
          .replaceAll("<pre>", '<pre tabindex="0">')
          .replaceAll("<table>", '<div class="scroll" tabindex="0"><table>')
          .replaceAll("</table>", "</table></div>"),
    },
  });
  return marked.parse(text.replace(/^# .+\n/, ""), { async: false });
}

/** Name a heading the way GitHub does, so that a link works in both places. */
function anchor(words: string, seen: Map<string, number>): string {
  const plain = words
    .replace(/<[^>]+>/g, "")
    .replace(/&[a-z#0-9]+;/g, "")
    .toLowerCase()
    .replace(/[^\p{L}\p{N}\s_-]/gu, "")
    .trim()
    .replace(/\s/g, "-");
  const before = seen.get(plain) ?? 0;
  seen.set(plain, before + 1);
  return before ? `${plain}-${before}` : plain;
}

/** Turn a link between files into a link between pages. Links to code go to the repository. */
export function target(href: string, slug: string): string {
  if (/^([a-z]+:|#|\/)/i.test(href)) return href;
  const at = new URL(href, `file:///docs/${slug}.md`);
  const page = /^\/docs\/(.+)\.md$/.exec(at.pathname);
  return page ? `/docs/${page[1]}${at.hash}` : `${SOURCE}/blob/main${at.pathname}${at.hash}`;
}

/** Our own pages may live in a folder of the address. */
function inFolder(href: string): string {
  return href.startsWith("/") ? BASE + href : href;
}

function escaped(text: string): string {
  return text.replaceAll("&", "&amp;").replaceAll('"', "&quot;").replaceAll("<", "&lt;");
}
