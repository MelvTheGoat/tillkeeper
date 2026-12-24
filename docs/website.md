# The website

The website shows what Tillkeeper does, and it is where people answer held payments. It is in [`web/`](../web), written in TypeScript with Next.js, a tool that builds websites.

## Run it

You need [Docker](https://docs.docker.com/get-started/get-docker/), which runs programs in closed boxes, and [uv](https://docs.astral.sh/uv/), which installs Python and our packages. Then, in the main folder:

```bash
make playground
```

Then open http://127.0.0.1:3300. This starts the service, a test chain with made-up money, the demo agents and the website. The first start takes some minutes, because it builds everything.

"Break it" and the live agents need an AI model. [How to give them one](../demo/README.md). Everything else works without it.

## The pages

| Page | What it shows | Kind of numbers |
|---|---|---|
| Home | Three real answers of our demo, and what Tillkeeper catches, misses, costs and forecasts | From the results below, each with its label |
| Live | [A recording of an attack](check-it-yourself.md#watch-a-recording) and saved runs of real AI models. In our demo, also what our agents did just now | AI agents with test money |
| Attack it | Each type of attack, payment by payment, in three sizes | Simulated |
| Break it | Your own text against our agent. If it wants to pay you, also the same without a check | Visitors of the website |
| Your data | [What Tillkeeper would have done](bring-your-own-data.md) with a file of your own past payments | Your own |
| Approvals | Payments that wait for you | Your own |
| Forecast | What each agent will probably spend | Your own |
| Budgets, and agents and keys | Your limits, your agents, and the button that stops everything | Your own |
| Results | All results, weak spots included | Each chart has its label |
| Docs | These pages. Add `.md` to an address for plain Markdown | |

Break it, approvals, forecast, budgets, and agents and keys need a server. [The public website](https://melvthegoat.github.io/tillkeeper/) does not have them, because it is made of [plain files](#as-plain-files). There, the page "Your data" shows the report about our example, and how to write one on your own machine.

The numbers come from the files in [`results/`](../results). Scripts write those files. Nobody types a number into a page. The three payments on the first page come from the running demo: [`make_example_answers.py`](../scripts/make_example_answers.py) saves them.

## The look

Cream, black and orange. [Why, and what each colour means](decisions/0026-the-look-of-the-website.md). All colours and sizes are in one file, [`globals.css`](../web/app/globals.css).

`make pictures` draws the icons and the picture that a shared link shows. `make film` makes the recording. The paper plane on the first page is our own picture, made with [Blender](https://www.blender.org/), a free program for 3D pictures.

## As plain files

`npm run plain` in `web/` builds the website without the pages that need a server. A file called `page.plain.tsx` is only in this version, and one called `page.server.tsx` only in the other. The result is a folder of plain files, `web/out`, that any host can serve. The addresses start with `/tillkeeper`, because that is where GitHub Pages puts them.

A workflow, [`website.yml`](../.github/workflows/website.yml), publishes them on GitHub Pages after each tested change. In your own copy of the repository, switch it on under **Settings, Pages, Source: GitHub Actions**. [Why we do it like this](decisions/0025-website-without-a-server.md).

## For your own Tillkeeper

The website needs only one setting: `TILLKEEPER_URL`, the address of your service. Then people log in with the owner, name and password that you made with [`make owner`](service.md#create-your-own-owner).

| Setting | What it is |
|---|---|
| `TILLKEEPER_URL` | The address of the Tillkeeper API |
| `PLAYGROUND_URL` | The address of the demo agents. Leave it empty for your own Tillkeeper |
| `SITE_ADDRESS` | The address of the website, such as `https://example.com`. Set it while you build. Search engines and chat apps need it to show a link and its picture |
| `VISITOR_ADDRESS_HEADER` | The header in which your host puts the visitor's internet address. Only for the demo |

Serve it over HTTPS. The part of your setup that ends HTTPS must set the header `X-Forwarded-Proto`. Without it, nobody can log in, except on the machine itself: somebody on the way could read the password. With it, the browser sends the session over HTTPS only.

## How it stays safe

Agents, sellers and visitors write some of the text on these pages. So we treat all of it as an attack.

- **Text stays text.** No page turns it into HTML or a link. Signs that are invisible, or that turn text around, show up as a mark.
- **Only our own scripts run.** On each page with such text, the browser runs only scripts that carry a random number, new for each visit.
- **The session is out of reach.** It is in a cookie that no script can read and that other websites cannot send. The website's server talks to the API, never the browser.
- **Nothing from others.** Fonts and scripts come from the same place as the pages. There is no tracking. [What is kept about visitors](privacy.md).

[The tests](../web/test/browser.test.ts) check this in a real browser. They also look for pages that are too wide for a phone, and for problems for people who use a screen reader or who see less contrast.

## The demo agents

[`playground/`](../playground) makes a sandbox for each visitor and runs our agents. It limits what visitors can use, and it says there what we keep about them.
