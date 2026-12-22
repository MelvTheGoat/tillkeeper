# 0019: The cheapest answer, one question for many payments, and an allowance for downtime

Date: 22 December 2026

## The answer with the lowest expected cost wins

The risk model gives a chance of a loss. We turn it into an answer by working out what `allow`, `hold` and `block` are each expected to cost. All prices are in one file, [`costs.toml`](../../src/tillkeeper/risk/costs.toml), and the policy can replace each one.

- **Why not two fixed limits?** They ignore the amount. A chance of 20% matters for $500 and not for half a cent.
- **The result is uncomfortable, and we show it.** A person's two minutes cost more than a hundred payments of a cent. So with small budgets the model almost never asks, and catches less than with fixed limits. [The numbers](../holds.md#what-it-saves-and-what-it-costs) are on the page.

**A bad payment is seldom alone,** so we add part of what the agent can still spend today. Our first version added all of it. In practice worlds this stopped far too many honest payments: for larger payments, the stops cost more than the thefts. Now we add the share that simulated attacks really took. We measured it on the worlds that also set the model's limits, never on the worlds in our results. An owner who fears the worst can set it to 1.

**One known flaw.** The engine counts a stopped task once for each payment. If one task makes ten payments and all are stopped, the real cost is about one stop, not ten. So the engine stops a little less than it should.

**One weak spot we cannot explain yet.** With large payments and rare attacks, the engine stops too much, and fixed limits would have cost less. We saw this in the final results, so we wrote it down and changed nothing.

## One question for many payments

A person is asked about a payee or an agent, and the answer counts for 24 hours. Otherwise a busy agent could raise a hundred questions in a minute.

- **A yes covers only payments up to the amount that the person saw.** Otherwise a seller could start small and take a lot after the yes.
- **An answer about the agent counts only if the model's strongest reason is about the agent.** The agent's words can only add things that a question is about, never remove one. So no text can turn a question about a strange payee into a harmless one. A test checks this with random cases.
- **A yes beats the model but no rule.** All rules run again after it.

## The signer counts what is spent while we are down

An allowance is a signed note from Tillkeeper: these payees, this much for one payment, this much in total. The signer already sits where nobody can pass it, so it does the counting.

- **Why not let the agent count?** A tricked agent would count wrong.
- **Why one hour?** A stop switch cannot reach an allowance. One hour is the longest that a stop can come too late.
- **Why does it come on top of the other limits?** Nobody can know the budget while the service is down. We add the total to the most that an agent could lose, so the owner sees it.
- **Why does the signer keep retry keys?** An answer can get lost just as Tillkeeper goes down. The agent then tries again with the allowance. Without the key, the signer could pay the same order twice.

## Webhooks follow an open format

We use [Standard Webhooks](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) 1.0.0, because owners can then check our signatures with libraries that exist already. Our tests check our messages with one of those.

We do not store the secret of a webhook. We work it out from one server key and the webhook's ID. So a stolen copy of the database does not let anyone fake our messages.
