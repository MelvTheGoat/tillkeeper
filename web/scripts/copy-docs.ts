/** Copy the docs next to the website's own files, so that agents can read them as plain text. */

import { cpSync, mkdirSync, readFileSync, rmSync, writeFileSync } from "node:fs";
import { dirname, join } from "node:path";
import { slugs, target } from "../lib/docs.ts";

const root = join(process.cwd(), "..");
const here = join(process.cwd(), "public");

for (const folder of ["docs", "schemas"])
  rmSync(join(here, folder), { recursive: true, force: true });
for (const slug of slugs()) {
  const text = readFileSync(join(root, "docs", `${slug}.md`), "utf8");
  // Links to other pages stay as they are. Links to code go to the repository.
  const linked = text.replace(/\]\((\.\.[^)\s]*)\)/g, (link, href) => {
    const to = target(href, slug);
    return to.startsWith("/docs/") ? link : `](${to})`;
  });
  const file = join(here, "docs", `${slug}.md`);
  mkdirSync(dirname(file), { recursive: true });
  writeFileSync(file, linked);
}
cpSync(join(root, "schemas"), join(here, "schemas"), { recursive: true });
cpSync(join(root, "llms.txt"), join(here, "llms.txt"));
cpSync(join(root, "examples/payments.csv"), join(here, "example-payments.csv"));
