# 0025: The public website is plain files

Date: 22 December 2026

## The question

[The small server](0024-one-small-server.md) costs about $42 a month, and the owner wants to pay nothing. What can we put online for free?

## What we decided

1. **The website can also be built as plain files:** `npm run plain`. A host of plain files runs no code of ours, so there is nothing to keep running and nothing to break into.
2. **Pages that need a server are left out:** "Break it", "Your data" and the pages for owners. Their files have names like `page.server.tsx`. [The docs](../website.md) say how to run them on your own machine. The public page "Your data" shows our example instead, and asks for no file.
3. **It is the same code and the same results.** There is no second website that could say something else.
4. **GitHub Pages serves the files.** [It is free for public repositories](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits). A workflow publishes each change of `main` after all tests have passed.

## What else we looked at

- **A free server at Oracle.** [2 processor cores and 12 GB of memory](https://docs.oracle.com/en-us/iaas/Content/FreeTier/resourceref.htm) would be enough for everything. But most people need a credit card to open an account, free servers can be sold out, and Oracle may take back a server that does little.
- **The start credits of AWS.** [Up to $200 for new customers](https://aws.amazon.com/about-aws/whats-new/2025/07/aws-free-tier-credits-month-free-plan). That pays for less than five months, and then somebody has to pay or move.

## What it costs us

- Visitors cannot attack the agent or answer a payment online. They have to run Tillkeeper themselves.
- [GitHub Pages is not meant for running a business](https://docs.github.com/en/pages/getting-started-with-github-pages/github-pages-limits). A paid service needs another host.
- We cannot send our own headers. The rule about what a browser may load is inside each page instead, and other websites can show our pages inside theirs. There is no button on them that could do harm.
- [GitHub stores the internet addresses of visitors](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection), for security. We do not see them.
