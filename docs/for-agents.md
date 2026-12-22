# For agents: MCP, command line and API

There are three ways to ask Tillkeeper about a payment. All three use the same check and give the same answer.

| Way | Good for |
|---|---|
| [MCP](#mcp) | Agents that call tools |
| [Command line](#command-line) | Agents and scripts that run commands |
| [API](#api) | Your own code |

**Asking is not enough to be safe.** An agent that asks by itself can also forget to ask. If the agent holds no wallet key, and only the signer does, it cannot pay without a yes. [This page](x402.md) shows how.

## What you need

- A running service. [Start one on your machine](service.md).
- A key for the agent, from `make key` or from a person at your company. Put it in the environment variable `TILLKEEPER_KEY`. Never put it in a prompt or a command.
- If the service is on another machine, its address in `TILLKEEPER_URL`.

A key belongs to one agent. It can ask, but it cannot change a limit or approve a held payment.

## What to do with the answer

| Answer | What it means | What the agent does |
|---|---|---|
| `allow` | The money is set aside for 60 seconds | Give `approval_token` to the signer, which signs this one payment |
| `hold` | A person must say yes first | Ask for the same decision again at `next_step.check_again_at`. After a yes, ask the seller for the price again. Pay only if the payee is the same and the price is not higher |
| `block` | Do not pay | Stop. If `next_step.action` is `ask_lower_price`, a price up to `max_amount` could be allowed. |
| An error, or no answer | Nothing was decided | Do not pay. Our libraries can use [an allowance](holds.md#if-tillkeeper-is-down) if the owner set one |

Every new payment needs its own `retry_key`. Send the same key again only to repeat the same request, for example after a lost answer. It then counts as one payment.

**Report a payment that failed before you try it again.** Tillkeeper then asks the blockchain if the money left anyway. If it did, the same payment is blocked for 10 minutes, so you do not pay twice.

Amounts are in the smallest unit. For USDC, `12500` means 0.0125 dollars.

## MCP

The server works with any MCP client, over standard input and output or over HTTP. It follows the MCP version of 28 July 2026 and also answers older clients.

To let the client start the server itself, from a copy of this repo:

```json
{
  "mcpServers": {
    "tillkeeper": {
      "command": "uv",
      "args": ["run", "--directory", "/path/to/tillkeeper", "tillkeeper", "mcp"],
      "env": { "TILLKEEPER_KEY": "the agent's key" }
    }
  }
}
```

To connect over HTTP, use the service's own address:

```json
{
  "mcpServers": {
    "tillkeeper": {
      "url": "http://127.0.0.1:8400/mcp",
      "headers": { "Authorization": "Bearer the agent's key" }
    }
  }
}
```

Clients differ a little in how they write this down. Check your client's own guide.

| Tool | What it does |
|---|---|
| `check_payment` | Ask if a payment may be made |
| `get_decision` | Read a decision again, for example after a hold |
| `report_outcome` | Say what happened after a payment |
| `get_budget` | See what the agent may still spend |
| `forecast_spend` | See [what the agent will probably spend](forecast.md), and how likely a budget is to run out |
| `look_up_payee` | See [what is known about a payee](forecast.md#how-much-a-payee-can-be-trusted). A high score is not a permission to pay |

No tool can change a limit or approve a payment. The answers never repeat what a seller wrote.

## Command line

From a copy of this repo, install the command `tillkeeper`:

```bash
uv tool install .
```

Ask about a payment:

<!-- test: 0 -->
```bash
tillkeeper check --amount 12500 --network eip155:84532 \
  --payee 0xabababababababababababababababababababab \
  --asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e \
  --resource https://seller.example/report \
  --task "Find a market report"
```

See what the answer would be, without setting any money aside:

<!-- test: 10 -->
```bash
tillkeeper check --dry-run --amount 600000 --network eip155:84532 \
  --payee 0xabababababababababababababababababababab \
  --asset 0x036CbD53842c5426634e7929541eC2318f3dCF7e
```

The payment can also come from a file, or from another program with `--file -`:

<!-- test: 0 -->
```bash
echo '{
  "retry_key": "order-17",
  "amount": "12500",
  "network": "eip155:84532",
  "payee": "0xabababababababababababababababababababab",
  "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
}' > payment.json
tillkeeper check --file payment.json > answer.json
case $? in
  0) echo "pay" ;;
  10) echo "wait for a person" ;;
  *) echo "do not pay" ;;
esac
```

See the budget, the forecast, what is known about a payee, or the exact format of a request:

<!-- test: 0 -->
```bash
tillkeeper budget
tillkeeper forecast
tillkeeper payee 0xabababababababababababababababababababab
tillkeeper schema payment-request
```

Some commands need no service:

- `replay` shows what Tillkeeper would have done with [your own past payments](bring-your-own-data.md).
- `simulate`, `attack` and `bench` [make up data and test with it](bring-your-own-data.md#make-up-data). They work only from a copy of this repo.

`check` can also read [a file of bank payments or the message of an x402 seller](other-payments.md) with `--format`. The other commands are `decision`, `report`, `cards`, `mcp` and `serve`. `tillkeeper --help` lists them all.

In a terminal, the tool prints a few plain lines. Anywhere else, or with `--json`, it prints one JSON object. It never asks a question. The exit code is always one of these:

| Exit code | Meaning |
|---|---|
| 0 | allow, or the command worked |
| 1 | a mistake in this tool. Please report it |
| 2 | the command was not written correctly |
| 10 | hold: a person must answer first |
| 20 | block: do not pay |
| 30 | the request was refused, see the error. Do not pay |
| 40 | no answer right now. Do not pay. Try again later |

## API

No account? An agent can also [pay for one check over x402](other-payments.md#pay-per-check), if the service offers it.

<!-- test: 0 -->
```bash
curl --fail --silent "$TILLKEEPER_URL/v1/budget" \
  --header "Authorization: Bearer $TILLKEEPER_KEY"
```

[`schemas/openapi.json`](../schemas/openapi.json) describes every call. [This page](contracts.md) explains each field.

An error has a fixed `code`, a `message`, a `next_step`, and `retry`, which says if trying again can help:

```json
{
  "error": {
    "code": "retry_key_reused",
    "message": "This retry key was already used for a different payment.",
    "next_step": "Use a new retry key for each new payment.",
    "retry": false,
    "fields": []
  }
}
```

## What is missing

- `tillkeeper` is not on PyPI yet.

Tests run every command on this page that asks the service something, on every push.
