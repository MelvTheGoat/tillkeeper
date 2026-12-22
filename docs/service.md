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
| Worker | Gives back money for payments that never happened, closes holds that nobody answered, and loads the [sanctions list](decisions/0013-sanctions-list.md) | none |
| Postgres | The database | `127.0.0.1:55432` |
| Redis | Counts requests for the rate limits | `127.0.0.1:56379` |

The passwords in `compose.yaml` are public. Never use that file on a server.

## Try to cheat it

```bash
make smoke
```

This creates a new owner and an agent, gets one payment approved, and then tries to pay in ways that must fail: with no token, a made-up token, a changed token, another payee, another amount, and the same token 100 times at once. It also tries to use the agent's key to do what only a person may do. Every line must say `ok`.

## Create your own owner

```bash
make owner
```

It asks for a password and creates an owner called `me` with a person called `ada`, using [the example policy](../examples/policy.toml).

Then make a key for its agent `research-bot`. It is shown only once:

```bash
make key
```

[This page](for-agents.md) shows what an agent can do with it.

## The API

The page `http://127.0.0.1:8400/docs` lists every call. The same list is in [`schemas/openapi.json`](../schemas/openapi.json).

There are two kinds of caller, and they cannot do each other's work:

| Who | Can do |
|---|---|
| An agent, with its key | Ask for a check, read its own decisions and budget, report what happened |
| A person, after logging in | Everything else: answer holds, change the policy, use the stop switches, make and revoke agent keys |

A login lasts 12 hours. A key is shown once. We store only a hash of it, which is a one-way code that cannot be turned back into the key.

## What happens in a check

1. The same retry key as before gets the same answer as before.
2. Exact rules run: who is asking, stop switches, the payee, the US sanctions list, the asset, the end time of the offer, a [repeat of a payment that did go through](decisions/0015-benchmarks-and-repeats.md), secrets or personal data in the text, and every limit.
3. If a rule blocks the payment, the answer is `block`. If the payment is above the approval limit, the answer is `hold`, and a person must say yes. The rules run again after the yes.
4. If all is fine, the money is set aside and the answer is `allow`, with a token that works once and for 60 seconds.

There is no risk model yet. Every decision says `"scored_by": "rules"` and has no risk score.

`http://127.0.0.1:8400/health` shows the date of the sanctions list in use. The first download starts with the worker and takes up to a minute.

## How fast it is

```bash
make load
```

This prints how many checks per second your machine can answer. The target is 500 per second, with 99 of 100 answers in under 50 milliseconds, on one machine with 4 processor cores. **We have not reached it yet.** Results so far, with the exact rules only:

| Date | Machine | Checks per second | Half under | 99% under |
|---|---|---|---|---|
| 21 December 2026 | 4 cores, x86_64, shared cloud machine | 413 | 37 ms | 91 ms |

The program that sends the checks ran on the same machine and used some of its power.

## What is missing

- It does not run in the cloud yet.
- Nothing tells a person that a payment is waiting. They have to look.
- If Tillkeeper is down, nothing gets paid. The setting `when_down` is read but does nothing yet.
