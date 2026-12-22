# Holds, costs and what happens when Tillkeeper is down

A hold means that a person must say yes before a payment is made. This page shows how Tillkeeper decides when to ask, what the person sees, and how your own systems can hear about it.

## How the answer is chosen

Exact rules come first. If one of them is broken, the answer is `block`, and above your approval limit it is `hold`. This part is about the rest: payments that only the [risk model](models.md) finds odd.

Tillkeeper works out what each answer is expected to cost, and takes the cheapest:

- **Allow:** the chance of a loss, times the money at risk.
- **Hold:** a person's time, plus the cost of a stopped task if nobody answers, plus the losses that the person does not notice.
- **Block:** the cost of a stopped task, if the payment was honest.

The money at risk is this payment plus a part of what the agent can still spend in the next 24 hours, because a bad payment is seldom alone.

Every cost is in [`costs.toml`](../src/tillkeeper/risk/costs.toml) with its source, or marked as an assumption. You can replace each one in the policy:

```toml
[costs]
stopped_task = "20.00"
follow_up_share = 1.0
```

A higher `stopped_task` stops fewer payments. A higher `follow_up_share` stops more.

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
| The payee | For 24 hours, the risk model lets this agent pay this payee, up to the amount that the person saw | For 24 hours, this agent cannot pay this payee |
| The agent, for example because it suddenly pays far more often | For 24 hours, the risk model does not stop the agent for this kind of reason | For 24 hours, it does |

A yes about the agent never covers a strange payee. And an agent's own words cannot turn a question about a payee into one about the agent.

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
