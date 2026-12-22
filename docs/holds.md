# Holds, costs and what happens when Tillkeeper is down

A hold means that a person must say yes before a payment is made. This page shows how Tillkeeper decides when to ask, what the person sees, and how your own systems can hear about it.

## How the answer is chosen

Exact rules come first. If one of them is broken, the answer is `block`. If the policy wants a person to approve a payment, the answer is `hold`. This part is about the rest: payments that only the [risk model](models.md) finds odd.

Tillkeeper works out what each answer is expected to cost, and takes the cheapest:

- **Allow:** the chance of a loss, times the money at risk.
- **Hold:** a person's time, plus the cost of a stopped task if nobody answers, plus the losses that the person does not notice.
- **Block:** the cost of a stopped task, if the payment was honest.

The money at risk is this payment plus a part of what the agent can still spend in the next 24 hours, because a bad payment is seldom alone. So the budget decides when a question is worth it:

<!-- table: money-limits -->

| The agent can still spend today | Ask a person from a chance of | Block from |
| --- | ---: | ---: |
| $1.00 | never | 99.6% |
| $10.00 | never | 96.8% |
| $100 | never | 75.9% |
| $1,000 | 12.9% | 57.0% |
| $10,000 | 1.4% | 18.0% |

<!-- end -->

This is for a payment of one cent. **With a small budget, nobody is asked,** because a question costs more than it saves. The payment is then allowed, or blocked if a loss is very likely. The limits and rules always hold.

Every cost is in [`costs.toml`](../src/tillkeeper/risk/costs.toml) with its source, or marked as an assumption. You can replace each one in the policy:

```toml
[costs]
stopped_task = "20.00"
follow_up_share = 1.0
```

A higher `stopped_task` stops fewer payments. A higher `follow_up_share` stops more.

## What it saves and what it costs

**All numbers here are simulated.** They come from four worlds in [our simulator](simulator.md) that the model has never seen, and are for 1,000 payments. We asked about the same payments several times, each time with prices and budgets ten times larger. The person answers after 15 minutes, misses one question in five, and lets one loss in ten through. These three are assumptions, like the cost of a stopped task.

If 1 of 100 payments is part of an attack:

<!-- table: money-common -->

| Middle payment, and what decides | Loss without Tillkeeper | Loss | Honest payments stopped | Honest tasks stopped | Human minutes | Net saving |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| $0.004. Limits and rules | $0.11 | $0.057 | 3.86 | 0.75 | 8.18 | -$12.32 |
| $0.004. With the model, fixed limits | $0.11 | $0.02 | 3.92 | 0.83 | 13.8 | -$17.33 |
| $0.004. With the model, cheapest answer | $0.11 | $0.054 | 3.86 | 0.75 | 8.15 | -$12.30 |
| $0.04. Limits and rules | $1.10 | $0.57 | 3.86 | 0.75 | 8.18 | -$11.85 |
| $0.04. With the model, fixed limits | $1.10 | $0.20 | 3.92 | 0.83 | 13.8 | -$16.52 |
| $0.04. With the model, cheapest answer | $1.10 | $0.39 | 3.99 | 0.76 | 8.11 | -$11.66 |
| $0.40. Limits and rules | $11.01 | $5.71 | 3.86 | 0.75 | 8.18 | -$7.08 |
| $0.40. With the model, fixed limits | $11.01 | $2.01 | 3.92 | 0.83 | 13.8 | -$8.43 |
| $0.40. With the model, cheapest answer | $11.01 | $1.94 | 6.22 | 0.85 | 8.48 | -$4.34 |
| $4.00. Limits and rules | $110 | $57.10 | 3.86 | 0.75 | 8.18 | $40.59 |
| $4.00. With the model, fixed limits | $110 | $20.08 | 3.92 | 0.83 | 13.8 | $72.55 |
| $4.00. With the model, cheapest answer | $110 | $11.79 | 10.2 | 1.3 | 11.8 | $78.70 |

<!-- end -->

If 1 of 1,000 is:

<!-- table: money-rare -->

| Middle payment, and what decides | Loss without Tillkeeper | Loss | Honest payments stopped | Honest tasks stopped | Human minutes | Net saving |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| $0.004. Limits and rules | $0.011 | $0.0057 | 3.89 | 0.76 | 7.91 | -$12.21 |
| $0.004. With the model, fixed limits | $0.011 | $0.002 | 3.96 | 0.84 | 9.19 | -$13.87 |
| $0.004. With the model, cheapest answer | $0.011 | $0.0054 | 3.89 | 0.76 | 7.91 | -$12.21 |
| $0.04. Limits and rules | $0.11 | $0.057 | 3.89 | 0.76 | 7.91 | -$12.16 |
| $0.04. With the model, fixed limits | $0.11 | $0.02 | 3.96 | 0.84 | 9.19 | -$13.79 |
| $0.04. With the model, cheapest answer | $0.11 | $0.039 | 4.03 | 0.76 | 7.91 | -$12.21 |
| $0.40. Limits and rules | $1.10 | $0.57 | 3.89 | 0.76 | 7.91 | -$11.69 |
| $0.40. With the model, fixed limits | $1.10 | $0.20 | 3.96 | 0.84 | 9.19 | -$12.98 |
| $0.40. With the model, cheapest answer | $1.10 | $0.19 | 6.28 | 0.86 | 8.22 | -$12.35 |
| $4.00. Limits and rules | $11.01 | $5.71 | 3.89 | 0.76 | 7.91 | -$6.92 |
| $4.00. With the model, fixed limits | $11.01 | $2.01 | 3.96 | 0.84 | 9.19 | -$4.88 |
| $4.00. With the model, cheapest answer | $11.01 | $1.18 | 10.3 | 1.31 | 11.2 | -$9.32 |

<!-- end -->

**For small payments, stopping costs more than the attacks take.** Nearly all of that cost comes from the limits and rules. Somebody has to answer the questions about payments above the approval limit, and somebody has to finish the tasks that hit a limit. With the cheapest answer, the model adds almost nothing to it.

**Why use limits at all, then?** An attack in the simulator ends by itself. A real one can go on until the wallet is empty, and the limits are what stops it. These tables cannot show that.

**Where the cheapest answer does badly:** with large payments and rare attacks, it stops too many honest payments, and fixed limits would have cost less. We do not know yet why.

The cheapest answer is not the one that catches most. This is the share of simulated attacks that were stopped at least once, where all types count the same:

<!-- table: money-caught -->

| Middle payment | Limits and rules | With the model, fixed limits | With the model, cheapest answer |
| --- | ---: | ---: | ---: |
| $0.004 | 37% | 84% | 38% |
| $0.04 | 37% | 84% | 48% |
| $0.40 | 37% | 84% | 69% |
| $4.00 | 37% | 84% | 88% |

<!-- end -->

With very small payments, the model almost never steps in, so the service catches hardly more than the rules alone. **If you would rather catch more and pay for it,** set `follow_up_share` to 1.

How much follows a bad payment matters most. Here are three choices, for payments 100 times larger than in the simulator, if 1 of 100 is part of an attack:

<!-- table: money-follow -->

| After a bad payment | `follow_up_share` | Attacks caught | Loss | Honest tasks stopped | Human minutes | Net saving |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Only this payment is lost | 0 | 55% | $2.87 | 0.75 | 7.96 | -$4.04 |
| As in simulated attacks | 0.025 | 69% | $1.94 | 0.85 | 8.48 | -$4.34 |
| All that is left of the day's budget is lost | 1 | 90% | $1.01 | 2.23 | 15.6 | -$19.94 |

<!-- end -->

We use the middle row. It is what simulated attacks took, measured on other worlds than the ones in these tables. It differs a lot from world to world, and a real thief may take more. In these worlds, looking only at the payment itself would have cost a little less. We kept our number, because changing it after seeing the results would make them look better than they are.

## Payees that nobody has approved

A tricked agent usually pays somebody new. So the policy can set how much all your agents together may spend on new payees in any 24 hours:

```toml
[approval]
new_payees_per_day = "0.50"
```

A payee counts as new until a person has approved it. That happens in two ways: it is in `payees.allowed`, or a person said yes when Tillkeeper asked. Payments to new payees go through until the limit is used up. After that, Tillkeeper asks a person about each new payee, once.

**This limit is exact.** However clever an attack is, all payees that you have not approved get no more than this together in a day. With `"0"`, nobody new gets anything without your yes. Then your agents can no longer try out a new shop alone.

It does not help against a payee that you did approve. There, only your other limits and the risk model remain.

## A price far above the quote

An agent usually knows what it expects to pay, for example from the seller's page. If it says so, the policy can compare:

```toml
[approval]
times_quote = 1.5
```

If the bill is more than 1.5 times the quote, a person must say yes. The same goes for any price if the agent expected it to be free. Our libraries send the quote with the check, as [the x402 page](x402.md#tell-tillkeeper-what-you-expect-to-pay) shows.

The quote is only the word of the agent. An agent that leaves it out, or that repeats a false price from a page, gets no help from this. So use it together with the other limits.

## What the person sees

`GET /v1/holds` lists what waits for an answer, the most urgent first. Each entry holds:

| Field | What it says |
|---|---|
| `decision` | The amount in normal form, the risk and up to three reasons |
| `request` | The task, the payee, the address and the rest of what the agent asked for. Secrets are hidden |
| `waiting` | How many payments wait for this one answer |
| `if_yes` | What happens after a yes |
| `if_no` | What happens after a no |
| `if_no_answer` | Always the same: nothing is paid |
| `answer_by` | When the question closes |

A person answers with `POST /v1/holds/{decision_id}/answer`. The policy sets how long a question stays open, under `[approval]`.

**A yes never breaks a rule.** All exact rules run again after it: the limits, the stop switches, blocked payees and the sanctions list. Only the risk model has to give way, because the person has seen the payment.

## What an answer counts for

One question can cover many payments, so nobody has to answer the same thing twice.

| The question is about | A yes means | A no means |
|---|---|---|
| This payment, for example because it is above the approval limit | This payment may be made | This payment is not made |
| A new payee, because of `new_payees_per_day` | From now on, all your agents may pay this payee, up to the amount that the person saw at a time | For 24 hours, none of your agents can pay this payee |
| The payee, because the risk is high | For 24 hours, the risk model lets this agent pay this payee, up to the amount that the person saw | For 24 hours, this agent cannot pay this payee |
| The agent, for example because it suddenly pays far more often | For 24 hours, the risk model does not stop the agent for this kind of reason | For 24 hours, it does |

A yes about the agent never covers a strange payee. And an agent's own words cannot turn a question about a payee into one about the agent. [Decision 0019](decisions/0019-costs-holds-and-downtime.md) explains why that matters.

## If the price is old by then

A person may need an hour, and a price can change in that time. So after a wait, our libraries and the gateway ask the seller for the price again. They pay without a new question only if the payee, the token, the network and the address are the same and the price is not higher. Anything else is a new payment with a check of its own.

The signer makes sure of the same thing. It signs the approved amount or less, to the approved payee only.

## Webhooks

A webhook is a message that Tillkeeper sends to an address of yours when something happens. A person adds one with `POST /v1/webhooks` and the address. The answer shows a secret, once.

| Message | When |
|---|---|
| `webhook.added` | Right after you add the address, so that you can test it |
| `hold.opened` | There is a new question for a person. It holds the same fields as the list above |
| `hold.closed` | A person answered, or nobody did in time |
| `warning.added` | There is a new [warning](forecast.md) |

The messages follow [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md), an open format. Libraries for many languages can check the signature. **Always check it.** Anyone can send a message to your address, and only ours has the right signature.

- A message can arrive twice. The header `webhook-id` stays the same, so you can tell.
- If your address does not answer with a 2xx status, we try again after 5 seconds, 5 minutes, 30 minutes and so on, up to ten times in about three days.
- Status 410 means "stop sending", and removes the webhook.
- The address must start with `https://` and be on the public internet. Otherwise an owner could make our worker talk to machines inside our own network. If you run Tillkeeper yourself, `TILLKEEPER_PRIVATE_WEBHOOKS=yes` allows both.
- A message never holds an approval token, and nobody can answer a hold through a webhook.

`GET /v1/webhooks` shows what went wrong with the last try, if anything did.

## If Tillkeeper is down

Then nothing is paid. This is the default, and the safest choice.

An owner can allow small payments to known payees for that time:

```toml
[when_down]
allow_known_payees = true
per_payment = "0.05"
total = "1.00"
```

Each agent then gets a signed allowance, which works for one hour. Our libraries fetch a new one every ten minutes. They use it only if Tillkeeper cannot be reached or answers with a server error, and never after a hold or a block.

- **Known** means that the payee is on your `allowed` list, or that this agent has paid it at least 3 times, first more than a day ago, and never complained.
- The signer checks the payee, the amount and the total. `total` is for all your agents together, in any 24 hours.
- It works for the first token in the policy's `assets` list only.
- The risk model does not see these payments. Their decisions say `"scored_by": "allowance"`, so you can always find them.
- When Tillkeeper is back, it asks the signer about them, usually within seconds, and counts them in all budgets.

**What this costs in safety.** The total comes on top of your other limits, because nobody can count them during that time. The budget view adds it to the most that an agent could lose. And a stop switch reaches an allowance only when it runs out, after up to an hour.

If the signer is down, nothing can be paid at all.
