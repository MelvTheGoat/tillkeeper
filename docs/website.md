# The website

The website shows what Tillkeeper does, and it is where people answer held payments. It is in [`web/`](../web), written in TypeScript with Next.js, a tool that builds websites.

## Run it

```bash
make playground
```

Then open http://127.0.0.1:3300. This starts the service, a test chain with made-up money, the demo agents and the website. The first start takes some minutes, because it builds everything.

"Break it" and the live agents need an AI model. [How to give them one](../demo/README.md). Everything else works without it.

## The pages

| Page | What it shows | Kind of numbers |
|---|---|---|
| Home | The problem, what we catch, and three ways to connect | From the results below, each with its label |
| Live | Saved runs of real AI models. In our demo, also what our agents did just now | AI agents with test money |
| Attack it | Each type of attack, payment by payment, in three sizes | Simulated |
| Break it | Your own text against our agent | Visitors of the website |
| Your data | [What Tillkeeper would have done](bring-your-own-data.md) with a file of your own past payments | Your own |
| Approvals | Payments that wait for you | Your own |
| Forecast | What each agent will probably spend | Your own |
| Budgets, and agents and keys | Your limits, your agents, and the button that stops everything | Your own |
| Results | All results, weak spots included | Each chart has its label |
| Docs | These pages. Add `.md` to an address for plain Markdown | |

The numbers come from the files in [`results/`](../results). Scripts write those files. Nobody types a number into a page.

## For your own Tillkeeper

The website needs one setting: `TILLKEEPER_URL`, the address of your service. Then people log in with the owner, name and password that you made with [`make owner`](service.md#create-your-own-owner).

| Setting | What it is |
|---|---|
| `TILLKEEPER_URL` | The address of the Tillkeeper API |
| `PLAYGROUND_URL` | The address of the demo agents. Leave it empty for your own Tillkeeper |
| `VISITOR_ADDRESS_HEADER` | The header in which your host puts the visitor's internet address. Only for the demo |

Serve it over HTTPS. The part of your setup that ends HTTPS must set the header `X-Forwarded-Proto`. Then the browser sends the session over HTTPS only.

## How it stays safe

Agents, sellers and visitors write some of the text on these pages. So we treat all of it as an attack.

- **Text stays text.** No page turns it into HTML or a link. Signs that are invisible, or that turn text around, show up as a mark.
- **Only our own scripts run.** On each page with such text, the browser runs only scripts that carry a random number, new for each visit.
- **The session is out of reach.** It is in a cookie that no script can read and that other websites cannot send. The website's server talks to the API, never the browser.
- **Nothing from others.** Fonts and scripts come from our own server. There is no tracking.

[The tests](../web/test/browser.test.ts) check this in a real browser. They also look for pages that are too wide for a phone, and for problems for people who use a screen reader or who see less contrast.

## The demo agents

[`playground/`](../playground) makes a sandbox for each visitor and runs our agents. It limits what visitors can use, and it says there what we keep about them.
