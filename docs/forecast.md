# Forecasts, slow drains and payees

Three parts of Tillkeeper look further than one payment. None of them can allow a payment.

| Part | Question | Who sees the answer |
|---|---|---|
| [Forecast](#the-forecast) | What will this agent spend, and when does a budget run out? | The agent and the owner |
| [Slow-drain test](#slow-drains) | Has an agent been spending more than usual for days? | The owner |
| [Trust score](#how-much-a-payee-can-be-trusted) | What speaks for this payee? | The agent and the owner |

## Use them

An agent can call the tools `forecast_spend` and `look_up_payee`, or use [the command line](for-agents.md#command-line). Each agent can ask for 10 forecasts a minute. A person can read the warnings of the last days at `GET /v1/warnings`. The worker looks at all agents once an hour.

An owner sets how often to be warned:

```toml
[warnings]
budget_chance = 0.5    # Warn if a budget will run out within 24 hours with at least this chance.
slow_drain_days = 100  # Expect about one false slow-drain warning per agent in this many days. 0 turns them off.
```

**A warning never stops a payment.** Nothing sends the warnings to a person yet. That comes with milestone 10.

## The forecast

We make 400 possible futures of 30 days. Each day of a future is a real past day of the same agent, picked at random, and newer days are picked more often. The forecast is what most of these futures have in common. A budget runs out in some of them, and the share is the chance that we give. No AI model takes part.

Each forecast is a range. The real spending should land inside it in 8 of 10 cases.

### Simulated agents

The error is how far the forecast was off, as a share of what the agent usually spends in that time. Lower is better. The middle error is the one that half of the forecasts beat. The average is much higher, because a few agents spend almost nothing for a long time and then a lot.

<!-- table: forecast-simulated -->

| Middle error (average error) | Ours | Same as last time | Average of 7 days | Average of all days | Real value inside our range | Forecasts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Next hour | 0.00 (0.84) | 0.00 (1.58) | 0.89 (1.68) | 1.00 (1.69) | 95% | 1,180 |
| Next day | 0.45 (1.08) | 0.73 (1.42) | 0.73 (1.26) | 0.97 (1.20) | 85% | 1,180 |
| Next 30 days | 0.27 (1.75) | 0.36 (1.84) | 0.39 (1.92) | 0.29 (1.76) | 82% | 1,180 |

<!-- end -->

### Public payments

These are forecasts for wallets that paid x402 sellers on Base. **We do not know which of them are agents.** The data covers 30 days, so we forecast at most 7 days.

Here the simple rules do well. For the next day, "same as yesterday" is closer in the typical case, because many of these wallets do the same every day. Our average error is lower, because we are less wrong when something changes. And our range for 7 days is too narrow: the real value should land inside it in 80% of cases.

<!-- table: forecast-public -->

| Middle error (average error) | Ours | Same as last time | Average of 7 days | Average of all days | Real value inside our range | Forecasts |
| --- | ---: | ---: | ---: | ---: | ---: | ---: |
| Next hour | 0.00 (0.82) | 0.00 (1.21) | 0.83 (1.38) | 1.00 (1.47) | 95% | 2,328 |
| Next day | 0.22 (3.38) | 0.15 (3.46) | 0.45 (3.48) | 0.67 (3.55) | 87% | 2,328 |
| Next 7 days | 0.30 (1.62) | 0.30 (1.65) | 0.30 (1.65) | 0.38 (1.66) | 70% | 2,328 |

<!-- end -->

### New agents

A new agent has little past. So it borrows days from other agents of the same owner: when they are busy, but not how much they spend. This helps on the first days and hardly matters after a week. These are 30-day forecasts for simulated agents:

<!-- table: forecast-new -->

| Age of the agent | Middle error alone | Middle error with borrowing | Inside the range alone | Inside the range with borrowing | Agents |
| --- | ---: | ---: | ---: | ---: | ---: |
| 1 day | 0.84 | 0.69 | 50% | 84% | 94 |
| 3 days | 0.60 | 0.55 | 62% | 70% | 94 |
| 7 days | 0.42 | 0.41 | 63% | 65% | 92 |

<!-- end -->

### Budget warnings

We gave each simulated agent a budget that is sometimes too small, and followed it until it ran out. "Right" means that it ran out within 24 hours of the warning. The simple rule warns when 80% of the budget is used. It warns before more budgets end, but most of its warnings are wrong. You choose the trade-off with `budget_chance`: 0.1 warns early and often, 0.5 seldom and more surely.

**For a budget of 24 hours, the warning is weak.** Agents spend too unevenly within a day. At the default of 0.5 it hardly ever comes in time.

<!-- table: forecast-budgets -->

| Budget and rule | Budgets that ran out | Warned before | Hours before, middle | Warnings | Right |
| --- | ---: | ---: | ---: | ---: | ---: |
| 24 hours, 10% chance | 228 of 268 | 51% | 14 | 779 | 15% |
| 24 hours, 25% chance | 228 of 268 | 22% | 10 | 194 | 26% |
| 24 hours, 50% chance | 228 of 268 | 4% | 4 | 20 | 45% |
| 24 hours, 80% used | 228 of 268 | 15% | 9 | 146 | 23% |
| 30 days, 10% chance | 208 of 281 | 79% | 15 | 730 | 23% |
| 30 days, 25% chance | 208 of 281 | 58% | 12 | 352 | 34% |
| 30 days, 50% chance | 208 of 281 | 35% | 15 | 120 | 61% |
| 30 days, 80% used | 208 of 281 | 83% | 16 | 1,157 | 15% |

<!-- end -->

How honest are the chances? This is how often the budget ran out within 24 hours, for each chance that we gave:

<!-- table: forecast-chances -->

| Budget | We said, on average | It happened | Forecasts |
| --- | ---: | ---: | ---: |
| 24 hours | 1.2% | 4.9% | 8,029 |
| 24 hours | 11.0% | 10.0% | 3,545 |
| 24 hours | 32.4% | 26.6% | 388 |
| 24 hours | 58.3% | 36.4% | 33 |
| 24 hours | 82.1% | 100.0% | 2 |
| 30 days | 0.3% | 0.9% | 16,397 |
| 30 days | 11.8% | 10.5% | 2,469 |
| 30 days | 34.6% | 28.0% | 744 |
| 30 days | 60.8% | 62.1% | 243 |
| 30 days | 85.7% | 68.6% | 86 |

<!-- end -->

## Slow drains

A thief who takes a little each day stays under every limit. The risk model finds this if the money goes to a new payee. It cannot find extra purchases from a seller that the agent already knows, because each one looks normal.

So each finished day, we ask how high the spending was compared with earlier days. If nothing changed, high and low days come equally often. If high days keep coming, a score grows, like the winnings of a player who bets on "high" each day. At a set limit we warn the owner. The method is called a [conformal test martingale](glossary.md).

**It cannot tell a thief from more work.** Both raise the spending. The warning names the payee that grew most in the `data` field, so that a person can judge.

### How well it finds them

The drain here is 30 days of extra purchases from a known seller, at its usual prices. These are simulated agents. The weekly rule warns if a week costs far more than the four weeks before it, measured by how much this agent goes up and down. We set it so that it gives as many false warnings as our test. Agents spend so unevenly that it then finds almost nothing.

<!-- table: drain-found -->

| Drain | Found | Days to find it, middle | Weekly rule found | Days to find it, middle |
| --- | ---: | ---: | ---: | ---: |
| By chance, no drain | 3% | 7 | 4% | 12 |
| +25% spending | 50% | 17 | 3% | 10 |
| +50% spending | 75% | 15 | 4% | 7 |
| +100% spending | 95% | 12 | 3% | 7 |
| +200% spending | 99% | 9 | 5% | 4.5 |

<!-- end -->

"By chance" shows how often a warning comes in 30 days without any drain.

Other checks do not see this drain:

<!-- table: drain-others -->

| If a drain doubles the spending | Result |
| --- | ---: |
| Extra payments that the risk model stops | 0.0% |
| Honest payments that it stops | 0.1% |
| Agents that go over their owner's limit for a day | 11% |
| The same agents without a drain | 8% |

<!-- end -->

### False warnings

<!-- table: drain-limits -->

| `slow_drain_days` | Real days for each false warning | A drain of +50%: found | Days to find it, middle |
| --- | ---: | ---: | ---: |
| 30 | 288 | 87% | 11 |
| 100 | 830 | 75% | 15 |
| 365 | 1,936 | 61% | 18 |

<!-- end -->

## How much a payee can be trusted

Every payee starts at 33 of 100: the score of a payee that we know nothing about. Good signs raise it, complaints lower it.

| Sign | What it does |
|---|---|
| Buyers on the public blockchain | Each one counts by the money it spent at **other** sellers, up to 1 USDC. One that came back counts double. |
| Age | Buyers count fully once the payee is 30 days old |
| Changing prices | Take away up to a fifth of what the buyers bring |
| Other owners in the same installation | Count if at least 5 of them paid it |
| A complaint from one of your agents | Weighs as much as three good buyers |

What the agent says in favour of a payee never counts, and neither does what the payee says about itself.

**Fake buyers.** Anyone can make a thousand wallets that all pay one seller. They change nothing here, because they spent no money elsewhere. "Elsewhere" means at one of 50 sellers with many buyers. We count only buyers that also bought from other sellers in the list, so one fake seller with many fake buyers cannot get in. So a fake buyer must really spend its money at honest sellers. The table shows the least that this costs. The payee must also be 30 days old:

<!-- table: trust-cost -->

| Score | Least cost, USDC |
| --- | ---: |
| 50 | 1 |
| 80 | 7 |
| 95 | 37 |

<!-- end -->

**There is still a way to cheat.** Someone could make two fake sellers that both enter the list of 50, and let the same fake wallets buy at both. The money comes back to the attacker, so this costs only fees and work. It needs as many wallets as the smallest seller on the list has buyers. To close this gap, choose the sellers for the list yourself (`--anchors`).

The scores of real sellers on Base, as totals only:

<!-- table: trust-spread -->

| Score | 5% | 25% | Middle | 75% | 95% |
| --- | ---: | ---: | ---: | ---: | ---: |
| All 3,055 sellers | 33 | 38 | 52 | 71 | 85 |
| The 748 with at least 10 buyers | 61 | 74 | 79 | 84 | 91 |

<!-- end -->

**We cannot say how often the score is right.** No public list says which sellers are honest. The score is for choosing between sellers. The risk model does not use it.

### Load the public facts

The service knows nothing about the blockchain until you load a file. The first command downloads 30 days of public payments, which takes a few hours. The last one can also run on a server.

```bash
uv run python scripts/collect_payments.py
uv run python scripts/make_payee_facts.py
uv run python -m tillkeeper.service load-payees data/payee_facts.jsonl
```

The risk model then also uses three of these facts: when the payee was first seen, how fast it finds buyers, and how many come back. The data covers 30 days, so an older payee looks only that old. Make a new file from time to time: this one does not notice if a good seller turns bad. The file never goes into the repo.

## What is weak

- All numbers about slow drains and budgets come from our own simulator. Real agents may behave differently.
- The forecast expects the future to look like the past. It cannot foresee a new task.
- An agent needs 28 days of spending before the slow-drain test watches it.
- If an agent was drained from its first day, the drain is its normal spending. The test cannot see it.

`scripts/report_forecast.py` writes every number on this page. The simulated worlds in it were not used to choose any setting.
