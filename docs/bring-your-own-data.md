# Bring your own data

Do you have past payments of your agents, or of anything that pays by itself? Then you can see what Tillkeeper would have done with them: what it would have stopped, how much work that is for a person, and what it means in money.

You can do this in two places. Both write the same report.

| Where | What leaves your machine |
|---|---|
| [Command line](#on-your-own-machine) | Nothing |
| [The website](website.md) on a server, page "Your data" | Only the columns you choose. Your browser first gives payees and agents other names |

## On your own machine

From a copy of this repo, try it with our example. It is a made-up file with 974 card payments of three agents:

<!-- test: 0 -->
```bash
tillkeeper replay examples/payments.csv --mapping examples/mapping.toml
```

The file can be CSV, JSON lines (one JSON object in each line) or Parquet. For Parquet, install `tillkeeper[parquet]`. Files on the command line have no size limit. The website takes up to 10,000 payments.

A row needs three things: a time, a payee and an amount. The more you add, the more Tillkeeper can see.

| Our name | What it holds | Needed |
|---|---|---|
| `at` | When the agent asked to pay | Yes |
| `payee` | Who got the money: a name, an account or a wallet address | Yes |
| `amount` | The amount, such as `12.50` | Yes |
| `currency` | Such as `USD`, `EUR` or `USDC` | Yes, here or for all rows in the mapping file |
| `agent` | Which agent paid | No. Without it, all rows count as one agent |
| `resource` | The web address or name of what was bought | No |
| `quoted_amount` | The price that the agent expected | No |
| `task`, `payee_name`, `note` | Text that came with the payment. We look for passwords, keys and personal data in it | No |
| `retry_key` | Your number of the order. If it comes twice, it counts as one payment | No |
| `settled` | If the money moved in the end | No |
| `bad` | If the payment was fraud or a mistake | No, but see below |

## The mapping file

Your columns have other names. A small TOML file says which one holds what. [`examples/mapping.toml`](../examples/mapping.toml) shows every option:

```toml
[columns]
at = "date"
payee = "merchant"
bad = "disputed"

# For what is the same in every row and has no column.
[same]
currency = "USD"

[written]
amount = "smallest" # 1250 means 12.50
time = "seconds"    # counted from 1970
bad = ["yes"]       # the words that mean fraud or a mistake
```

A row that we cannot read is left out, and the report lists the first ten with the reason. We never guess what a row means.

## Your limits

Add your own [policy](contracts.md#policy-file) with `--policy policy.toml`. Then the report shows how your limits would have worked.

Without one, the first quarter of the payments sets the limits, and only the others are judged. One payment may then be twice as large as the largest so far, and 24 hours may cost three times as much as the busiest day. A person looks at every payment that is larger than the largest so far. This needs at least 40 payments in one currency.

## What the report says

- **The answers:** how many payments, and how much money, would have been allowed, held or blocked.
- **Why:** the first reason for each stop, and how often it came.
- **The work:** how many questions a person would have had to answer.
- **The money.** If your file says which payments were bad, the report compares the bad money that would not have left with what the questions and the wrong stops cost. If it does not, you get only a range: all stopped payments were bad, or all were fine.
- **Where the most money was stopped:** by agent, payee and day, with the row in your file.

The costs are the ones from [the page about holds](holds.md#what-it-saves-and-what-it-costs), with sources. The report lists them. If your costs are different, write them in your policy under `[costs]`.

## What it cannot tell you

- **The past would have gone differently.** An agent that is stopped may try something else, or a person may set a higher limit after the first question.
- **A file rarely says what the agent was told.** Many attacks can be seen only there: a page that asks for a "registration fee", or a secret in the text of a payment.
- **The risk model learned from simulated payments** of a few cents to a few dollars, on x402. Your payments may look different, and then it makes more mistakes.
- **No view of a blockchain, and no other owners.** The live service knows more about a payee than your file does.
- **If your file does not say what was bad, the report assumes that a person always says yes.**
- It never asks a real person. It assumes that a person answers after 10 minutes.

## Hide who is in the file

Do you want somebody else to write the report, or to send us a file with a bug report? Hide the IDs first. The script needs only Python, no other package:

<!-- test: 0 -->
```bash
python3 scripts/hash_ids.py examples/payments.csv hidden.csv \
  --ids merchant,agent --keep date,amount,currency,disputed
```

It copies only the columns that you name. Each ID gets a new name that depends on a secret, which the script saves in `ids.secret`. The same ID always gets the same name, so the report stays the same. Without the secret, nobody can find out which name belongs to which ID, not even by trying every account number there is. Never send the secret.

`--addresses` does the same for web addresses, and keeps that two pages belong to the same site.

Hidden IDs do not make a file anonymous. Somebody who knows one of your payments, with its time and amount, can still find it in there.

## Make up data

The simulator writes files that `replay` can read without a mapping. That is useful for tests of your own:

<!-- test: 0 -->
```bash
tillkeeper simulate --out made-up.jsonl --agents 5 --days 30
tillkeeper replay made-up.jsonl
```

You can also let one kind of attack loose on your own limits, and see every payment with its answer:

<!-- test: 0 -->
```bash
tillkeeper attack list
tillkeeper attack slow_drain --policy examples/policy.toml
```

Both need the test tools, so they work only from a copy of this repo, with `uv run tillkeeper`. `tillkeeper bench` runs [the public benchmark](benchmarks.md), after you download it with `uv run python scripts/download_benchmarks.py`.
