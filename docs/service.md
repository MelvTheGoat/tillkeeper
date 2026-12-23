# Run Tillkeeper on your machine

Everything here uses test money. You need [uv](https://docs.astral.sh/uv/) and Docker with Compose.

```bash
make up
```

This makes new keys in `.local`, then starts five parts:

| Part | What it does | Address |
|---|---|---|
| API | Checks payments and keeps the budgets | `127.0.0.1:8400` |
| Signer | Holds the wallet key and signs approved payments | `127.0.0.1:8401` |
| Worker | Gives back money for payments that never happened, closes holds that nobody answered, picks payments for [a second look](learning.md#look-at-a-few-payments-by-chance), tests new models in silence, loads the [sanctions list](decisions/0013-sanctions-list.md), [warns the owner](forecast.md) about budgets and slow drains, and sends [webhooks](holds.md#webhooks) | none |
| Postgres | The database | `127.0.0.1:25432` |
| Redis | Counts requests for the rate limits | `127.0.0.1:26379` |

The passwords in `compose.yaml` are public. Never use that file on a server. [A server needs more](operations.md).

## Try to cheat it

```bash
make smoke
```

This creates a new owner and an agent, gets one payment approved, and then tries to pay in ways that must fail: with no token, a made-up token, a changed token, another payee, a higher amount, and the same token 100 times at once. It also tries to use the agent's key to do what only a person may do. Every line must say `ok`.

## Create your own owner

```bash
make owner
```

It asks for a password and creates an owner called `me` with a person called `ada`, using [the example policy](../examples/policy.toml).

[How to add people or change a password](operations.md#people-and-passwords).

Then make a key for the agent `research-bot`. It is shown only once:

```bash
make key
```

[What an agent can do with it](for-agents.md).

## The API

[`schemas/openapi.json`](../schemas/openapi.json) lists every call, in a format that most API tools can open. The service has the same list at `http://127.0.0.1:8400/openapi.json`.

There are two kinds of caller, and they cannot do each other's work:

| Who | Can do |
|---|---|
| An agent, with its key | Ask for a check, read its own decisions, budget and [forecast](forecast.md), look up a payee, report what happened |
| A person, after logging in | Everything else: [answer holds](holds.md), read warnings, add webhooks, change the policy, use the stop switches, make and revoke agent keys |

A login lasts 12 hours. A key is shown once. We store only a hash of it, which is a one-way code that cannot be turned back into the key.

## What happens in a check

1. The same retry key as before gets the same answer as before.
2. Exact rules run: who is asking, stop switches, the payee, the US sanctions list, the asset, the end time of the offer, a [repeat of a payment that did go through](decisions/0015-benchmarks-and-repeats.md), secrets or personal data in the text, and every limit.
3. The [risk model](models.md) compares the payment with everything this agent did before, and gives it a chance of loss.
4. If a rule stops the payment, the answer is `block`. If [the policy wants a person to approve it](holds.md#payees-that-nobody-has-approved), for example because it is large, the answer is `hold`. If only the risk is high, Tillkeeper picks [the answer that is expected to cost least](holds.md). Everything runs again after a person's yes. A person can say yes to a high risk, but not to a broken rule.
5. If all is fine, the money is set aside and the answer is `allow`, with a token that works once and for 60 seconds.

If the service cannot be reached, nothing is paid. An owner can [allow a little for that time](holds.md#if-tillkeeper-is-down).

A decision with `"scored_by": "model"` has a `risk_score` from 0 to 1, and an `expected_loss`: that chance times the amount. `"scored_by": "rules"` means that the model could not be used, and only the exact rules decided.

To see the scores without letting the model stop anything, add this to the policy:

```toml
[risk]
act = false
```

**What the service remembers about an agent:** its usual amounts, times and pauses, its payees, and the sites and prices it bought from. Of a web address it keeps the site's name and a fingerprint of the rest. Of an internet address it keeps only a fingerprint of the wider network. Other owners never see any of this. In an installation with at least 30 owners, the model also uses how many of them paid a payee. It uses their middle price for an offer if at least 3 of them bought it.

`http://127.0.0.1:8400/health` shows the date of the sanctions list in use. The first download starts with the worker and takes up to a minute.

## See it in a browser

`make playground` also starts [the website](website.md), on `http://localhost:3300`. People log in there with the owner, name and password from above. They answer held payments, change limits, make keys and see what each agent will probably spend.

The API has the same: `GET /v1/agents` lists the agents and their keys, and `GET /v1/decisions?limit=50` the newest answers, with what became of the money.

## Watch it

```bash
make monitoring
```

This starts two more parts, and shows three dashboards on `http://localhost:3000`: the service, the money and the risk model. [The runbook](runbook.md) says what each alert means and what to do. To see what 1,000 checks cost, say what your machines cost in an hour with `TILLKEEPER_USD_PER_HOUR`.

The API and the worker serve their numbers on port 9400, if `TILLKEEPER_METRICS_PORT` says so. That port is for your own network only.

The risk model [learns from what became of payments](learning.md).

## How fast it is

```bash
make load
```

This sends checks at one speed after another, and prints how long the answers took. It needs [k6](https://k6.io), an open tool for load tests, and downloads it as a container.

The goal is 500 checks per second, with 99 of 100 answers in under 50 milliseconds, on one machine with 4 processor cores. **We have not reached it yet.** This is the last result from one of [GitHub's machines with 4 cores](../.github/workflows/speed.yml), where everybody can see and repeat it:

<!-- table: speed-steps -->

| Checks sent each second | Answered | Half under | 95% under | 99% under |
| --- | ---: | ---: | ---: | ---: |
| 50 | 100.0% | 7 ms | 9 ms | 11 ms |
| 100 | 100.0% | 8 ms | 10 ms | 27 ms |
| 200 | 99.8% | 13 ms | 93 ms | 298 ms |
| 300 | 84.4% | 623 ms | 1,295 ms | 1,665 ms |
| 400 | 57.9% | 852 ms | 1,338 ms | 1,644 ms |
| 500 | 42.0% | 938 ms | 1,489 ms | 1,794 ms |

<!-- end -->

**Up to 100 checks per second, we keep the 50 milliseconds.** At 200, most answers are still quick, but the slowest are not. Between 200 and 300, the machine is full. From there on, a check waits longer than it works.

Everything ran on the same machine: the service, the database, and the program that sends the checks and uses some of the power itself. The test is harder than normal use, because every agent pays many times a second, so its memory is always full. This is where the time goes:

<!-- table: speed-parts -->

| Part | Processor time for one check |
| --- | ---: |
| API | 6.5 ms |
| Postgres | 7.0 ms |
| Redis | 0.1 ms |
| Worker | 0.6 ms |
| Together | 14.2 ms |

<!-- end -->

No single part is slow. But a check asks the database more than ten questions, one after another, and each one costs both sides some time. Asking them in fewer trips is what we would change next.

See also [what a check costs](cost.md), and [what to do when one machine is not enough](operations.md#when-one-database-is-not-enough).

## What is missing

- It does not run in the cloud yet.
- People log in with a password only. There is no second step.
- People are added and removed with [a command](operations.md#people-and-passwords), not on a page.
- Nothing is deleted by itself after some time. [What is kept](operations.md#what-is-kept-and-for-how-long).
