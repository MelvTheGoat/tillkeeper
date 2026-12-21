# Other tools that check agent payments

Checked on 21 December 2026. Everything here comes from what each tool says in public. We did not test any of them. "Not stated" means that we did not find it on the pages we read. It does not mean that the tool cannot do it.

Tillkeeper is not the first tool of this kind and not the only one. If something here is wrong or out of date, please open an issue.

## Side by side

| Tool | How it decides | Can the agent skip it? | Budgets | Published catch rates |
|---|---|---|---|---|
| [TollWarden](https://tollwarden.com) | Fixed checks. Answers allow, flag or block. | By default, yes: it gives advice. Its add-on for wallets refuses to sign a payment that was not scanned. | Rate limit and hourly spend cap | Yes, for one check, on its own test set |
| [smart402](https://smart402.com) | 13 types of rule that the owner sets. No model, by design. | It says no: the check runs outside the agent, in a hook before signing. If its service is down, payments go through unless you change a setting. | Rolling 24 hours, 7 days and 30 days | Not stated |
| [Coinbase](https://docs.cdp.coinbase.com/ai-agents/coinbase-for-agents/let-your-agent-pay.md) | Rules on payee, amount and network. Spending limits and human approval. | No. Coinbase checks before it signs. | Rolling 24 hours, reserved before signing | Not stated |
| [Fireblocks](https://developers.fireblocks.com/docs/x402-agent) | Rules on amount and speed, with human approval above a limit. | No. Fireblocks checks before it signs. | Hourly or daily | Not stated |
| [Natural](https://docs.natural.com/guides/controls/limits.md) | Limits per agent. A payment over a limit waits for a person. | No. Natural moves the money, and an agent's key cannot change limits. | Calendar day and calendar month | Not stated |
| [Payman](https://paymanai.com) | A rule layer for banks that the AI model cannot change, with a stop switch. | It says no. | Not stated | Not stated |
| [Skyfire](https://www.skyfire.xyz/product) | Proves who owns an agent. Spending limits per agent. | Not stated | Limit per agent | Not stated |
| [gordonguard](https://github.com/BuildWithGordonAI/agentcommercebench) | Rules with limits fitted to honest traffic, plus a check of the agent's text. | Depends on how you add it to your code. | Compares each agent with its own past | Yes, for the whole system, on a public benchmark |
| [presidio-hardened-x402](https://pypi.org/project/presidio-hardened-x402/) | Finds personal data in payments. Also checks for repeated payments, a changed payee and a price that climbs in small steps. | Depends on how you add it to your code. | Per agent, per address and per time window | Yes, for personal data only |
| [x402-firewall](https://pypi.org/project/x402-firewall/) | Limits, blocked and allowed sellers, human approval. | Depends on how you add it to your code. | Per run of the agent | Not stated |
| 402Sentinel | Scored payees and payments, and learned from outcomes. | It gave advice. | Suggested caps | Not stated |

402Sentinel [closed on 31 October 2026](https://402sentinel.com). Its makers warn people not to send payments to its address.

## Who publishes results

Three of these tools publish some numbers. They deserve credit for it.

- **gordonguard** comes from the authors of Agentic Commerce Bench. Their [paper](https://arxiv.org/abs/2609.35886) reports a catch rate for each of 20 attack types. It flags 6.5% of honest sessions. The authors say that eight of the 20 types are caught no more often than honest sessions are flagged.
- **TollWarden** publishes [a test of its prompt injection check](https://tollwarden.com/guides/prompt-injection-benchmark), dated 15 October 2026. All 85 attacks were flagged or blocked. Of 38 honest cases, none were blocked and 18 were flagged. One more honest case is blocked by mistake, and they say so. They wrote the test cases themselves, and they state that the result does not show how many new attacks they would catch.
- **presidio-hardened-x402** has a [paper](https://arxiv.org/abs/2604.11430) that measures how well it finds personal data, on 2,000 made-up examples.

## What we take from this

Some of our plans are already normal elsewhere:

- **Checking before signing** is what Coinbase, Fireblocks and Natural do. TollWarden offers it as an add-on.
- **Rolling limits that reserve money first** exist at Coinbase.
- **Human approval** exists in most of these tools.

These are the gaps we aim to fill. None of it is built yet.

1. **A trained risk model, compared with rules alone.** We found no live tool here that says it scores payments with a trained model. smart402 avoids one on purpose, because fixed rules always give the same answer and are easy to explain. We must show that a model adds enough to be worth it.
2. **Results for the whole system.** We will publish catch rates and false alarm rates for every attack type, on outside tests as well as our own. One command will rebuild them.
3. **A spending forecast.** We found limits and alerts, but no forecast of when a budget will run out.
4. **Decisions in money terms.** We found no live tool here that weighs the likely loss against the cost of stopping a task or asking a person.
5. **Works with any wallet or payment type.** The strongest checks above belong to one wallet or payment company.

## When another tool fits better

- You already keep your money with Coinbase, Fireblocks or Natural, and simple limits are enough. Use theirs.
- You need every decision to follow a rule that you wrote. Look at smart402.
- You are a bank that wants an agent inside your own app. Look at Payman.
- You need to prove who an agent belongs to. Look at Skyfire. It solves a different problem.
