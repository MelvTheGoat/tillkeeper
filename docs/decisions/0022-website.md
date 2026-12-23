# 0022: The website reads saved results, and a separate service runs the demo

Date: 22 December 2026

## The question

The website shows results, answers held payments, and lets strangers try to trick our agents. How do we build it without a second truth about our numbers, and without giving strangers a way into Tillkeeper?

## What we decided

1. **Results are read when the site is built,** from the same files that our scripts write. No page has a number typed by hand. A new result means a new build.
2. **The website's server talks to the API.** The browser only has a session cookie that scripts cannot read. The website has no rights of its own: it can do what the logged-in person can do.
3. **Demo agents live in their own service,** the playground. The website works without it. Nobody who runs Tillkeeper for themselves needs it.
4. **A sandbox is a normal owner.** Visitors use the same API, the same signer and the same pages as everybody else. So the demo cannot look better than the product.
5. **What visitors write is not saved.** We count tries, tricked agents and stopped payments, and nothing more. A sandbox is removed after a day, with its part of the event log. For everybody else, that log can only be added to.
6. **One AI task at a time, with a limit of tokens for each day.** A token is a piece of a word, and AI models are paid by the token. When the limit is reached, "Break it" closes until the next day.

## What else we looked at

- **Browser talks to the API directly.** Fewer steps, but then a script on the page could read the session.
- **Saved runs only, no live agents.** Cheaper and safer. But then a visitor cannot check our claims.
- **A chart library.** Our charts are bars and dots with a table under them. Plain HTML and CSS do that, work without scripts and load faster.

## What it costs us

- Two more programs to run for the demo.
- The website must be built again for each new result.
- The limits for visitors use their internet address. People behind the same address share them.
