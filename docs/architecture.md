# How Tillkeeper is built

How the parts of Tillkeeper work together. There are other pages on [how to run it](service.md), [which parts work today](../README.md#where-it-stands), and [who could attack it and what stops them](threat-model.md).

## The path of a payment

1. An agent wants to pay. It sends a payment request to Tillkeeper.
2. Tillkeeper checks exact rules, such as limits and blocked payees.
3. It scores the risk with trained models, using the history of the agent and the payee.
4. It picks the answer that costs the owner least on average: `allow`, `hold` or `block`.
5. If the answer is `allow`, it sets the money aside in the budget and returns an approval token.
6. The signer checks the token and signs that exact payment, once.
7. What happened next comes back as an outcome, and the models learn from it.

## Two rules that shape the design

**Text can never lower the risk.** Words from an agent, a seller or a web page can raise the score or leave it as it is. Only signed or observed facts can lower it. No AI chat model makes a decision.

**The agent never holds the key.** The signer is a separate service. Without a valid token, nothing gets signed.

## Folders

| Folder | What it holds |
|---|---|
| `src/tillkeeper` | The main package: the service, the MCP server and the command line tool |
| `signer` | The signer, kept separate on purpose ([decision 0001](decisions/0001-one-repo-separate-signer.md)) |
| `clients` | The Python and TypeScript libraries, and the gateway |
| `demo` | A demo shop, a facilitator, a local test chain and demo agents |
| `web` | The website |
| `playground` | The service behind the parts of the website that visitors can try |
| `monitoring` | Dashboards and alerts |
| `infra` | A small server for a public demo, as Terraform files. [Nothing is created yet](decisions/0024-one-small-server.md) |
| `research` | Everything around data and models. The service does not need it. |
| `results` | The numbers we publish, as files that scripts write |
| `tests` | Tests for the main package and the docs. The other folders have their own. |
| `scripts` | Small programs that rebuild files, try to cheat the service and measure it |
| `schemas` | The formats and the API as JSON files. Rebuild them with `make generate`. |
| `docs` | Guides, sources and decisions |
| `data` | Downloaded and generated data. Git ignores it. |
