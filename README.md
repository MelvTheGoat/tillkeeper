# Tillkeeper

**Website: [melvthegoat.github.io/tillkeeper](https://melvthegoat.github.io/tillkeeper/)**. Watch it stop an attack, and see the results and docs.

A risk check for AI agents that spend money.

An agent is software that uses an AI model to choose its own steps. Agents now pay for data, tools and bookings by themselves. Tillkeeper checks each payment before the money moves. The agent asks "can I make this payment?" and gets one of three answers, with reasons:

- `allow`: sign and pay.
- `hold`: wait for a person.
- `block`: do not pay.

It also forecasts what each agent will spend, and warns the owner before a budget runs out or when money leaks away slowly.

Does it really work? [Check it yourself](docs/check-it-yourself.md).

## Where it stands

**It checks and makes payments on your own machine, with test money only.** It has exact rules, budgets and a first risk model. The project started on 21 December 2026. This table shows what works.

| Part | State |
|---|---|
| Project setup, tests on every push | Works |
| [Comparison with other tools](docs/alternatives.md) | Done |
| [Payment request, decision, policy and token formats](docs/contracts.md) | Works |
| [Core check with exact rules, budgets and signer](docs/service.md) | Works on one machine, not in the cloud yet |
| [x402 payments, gateway, Python and TypeScript libraries](docs/x402.md) | Work on a local test chain. Not yet run with money on the public test network. |
| [MCP server and command line tool](docs/for-agents.md) | Work |
| [Cards, bank files and AP2 mandates](docs/other-payments.md) | Work in our own tests. No card company or bank has tried them with us |
| [A report on your own past payments](docs/bring-your-own-data.md) | Works, on your machine and on [a website with a server](docs/website.md) |
| [Real payment data](docs/data.md) | Collected and cleaned, as totals |
| [Simulator with 12 attacks](docs/simulator.md) | Works. Its results are always labelled as simulated |
| [Benchmarks](docs/benchmarks.md) | Work for limits, exact rules and the risk model |
| [Risk model](docs/models.md) | Works. It learned only from simulated payments |
| [Forecast, slow-drain test and payee trust score](docs/forecast.md) | Work |
| [Holds, costs, webhooks and downtime](docs/holds.md) | Work |
| [Tests with live AI agents](docs/live-agents.md) | Done with two small open AI models, on our own test chain |
| [Learning from what became of payments](docs/learning.md) | Works in tests. It has never seen a real payment |
| [Dashboards and alerts](docs/runbook.md) | Work |
| [Website](docs/website.md), with pages for owners and a demo that you can attack | Works on one machine. [Results and docs are online](https://melvthegoat.github.io/tillkeeper/) |

## The problem

- A web page can trick an agent into paying the wrong party.
- The standard x402 client allows up to $1 per payment by default, and it keeps no running total. Many small payments can still empty a wallet.
- In one test, nine of ten AI models raised a spending cap that only the owner should control.

Sources and dates are in [the facts page](docs/sources.md).

## Who it is for

Any company that lets software agents spend: fintechs, wallets, payment companies, marketplaces and software teams.

## Results

The average share of attacks caught, over all attack types:

<!-- table: summary -->

|  | Benchmark: attacks caught | Benchmark: honest sessions flagged | Simulated: attacks caught | Simulated: honest working days with a stopped payment |
| --- | ---: | ---: | ---: | ---: |
| Limits and rules | **29%** | 7.0% | **37%** | 4.1% |
| Limits, rules and the risk model | **40%** | 6.5% | **84%** | 5.6% |
| Best system in the benchmark's paper | **41%** | 6.5% | - | - |

<!-- end -->

The model stops a payment at fixed limits here, so that others can compare. **The live service also weighs what a stop costs, so it lets more small thefts through.** Simulated attacks caught:

<!-- table: money-caught -->

| Middle payment | Limits and rules | With the model, fixed limits | With the model, cheapest answer |
| --- | ---: | ---: | ---: |
| $0.004 | 37% | 84% | 38% |
| $0.04 | 37% | 84% | 48% |
| $0.40 | 37% | 84% | 69% |
| $4.00 | 37% | 84% | 88% |

<!-- end -->

See also [what that saves and what it costs](docs/holds.md#what-it-saves-and-what-it-costs).

The benchmark is [ACB](docs/benchmarks.md), which others made. The simulated results come from [our own simulator](docs/simulator.md), which also trained the model, so they look better than real life would. [The benchmark page](docs/benchmarks.md) shows every attack type, how sure each number is, and where we do badly. Scripts in this repo write every number.

## Use it

`make playground` starts everything on your own machine, with [a website](docs/website.md) on http://localhost:3300. You get an agent that shops with test money, and you can attack it.

`make up` starts only the core service. The [guide to the service](docs/service.md) shows how to use it, and how to try to cheat it. `make demo` also starts a demo shop and a scripted buyer that pays it.

There are two ways to connect an agent: [put the check between it and its wallet](docs/x402.md), or [let it ask by itself](docs/for-agents.md).

To work on the code, install [uv](https://docs.astral.sh/uv/), Docker and Node.js 22.18 or newer, then run:

```bash
make setup
make check
```

`make` on its own lists every command.

## Known limits

- It knows only test money: the Base Sepolia test network, and a test chain on your machine.
- No company publishes real, labelled fraud by paying agents. Our results come from public benchmarks, a simulator and our own test agents. Each one says which.
- **A new kind of attack often gets through.** We measured [how many the risk model catches](docs/models.md#attacks-that-it-has-never-seen) if it never learned from that type.
- **A thief who controls an agent and can try many times gets all that the limits allow.** [We tested it](docs/live-agents.md#a-thief-who-controls-the-agent). So choose limits that you can afford to lose.
- **It sees payments and nothing else.** It cannot protect a password, or a secret that an agent has already sent.
- **For payments of a few cents, people cost more than the thefts.** It pays off [from larger payments on](docs/holds.md#what-it-saves-and-what-it-costs).
- **One machine with 4 cores answers 100 checks a second within 50 milliseconds.** Our goal is 500. [Our load test](docs/service.md#how-fast-it-is).
- **Nobody from outside has examined its security.** We list [what we found ourselves](docs/threat-model.md#what-the-last-review-found), and [how to report a hole](SECURITY.md).

## Docs

- [For agents: MCP, command line and API](docs/for-agents.md)
- [Cards, bank files, mandates and pay per check](docs/other-payments.md)
- [Bring your own data](docs/bring-your-own-data.md)
- [How it is built](docs/architecture.md)
- [The risk model](docs/models.md)
- [Forecasts, slow drains and payees](docs/forecast.md)
- [Holds, costs and webhooks](docs/holds.md)
- [How the model learns](docs/learning.md)
- [Live AI agents and attacks on them](docs/live-agents.md)
- [Check it yourself](docs/check-it-yourself.md)
- [All results on one page](docs/results.md)
- [What it costs](docs/cost.md)
- [Settings, keys and backups on a server](docs/operations.md)
- [Dashboards, alerts and what to do](docs/runbook.md)
- [Attacks on Tillkeeper itself](docs/threat-model.md)
- [What happens to your details](docs/privacy.md)
- [The website](docs/website.md)
- [The formats](docs/contracts.md)
- [Other tools](docs/alternatives.md)
- [Facts we rely on](docs/sources.md)
- [Glossary](docs/glossary.md)
- [Decisions](docs/decisions)
- [`llms.txt`](llms.txt): the same list for AI tools

## Take part

[How to help](CONTRIBUTING.md), [how to report a hole](SECURITY.md) and [what changed](CHANGELOG.md).

## Licence

[Apache 2.0](LICENSE)
