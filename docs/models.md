# The risk model

Exact rules find exact things, such as a payment ID used twice. The risk model looks for the rest: a new payee that a web page suggested, a price that creeps up, money that leaves faster than usual. It gives each payment a chance of loss from 0 to 1, and can hold or block it.

**It learned only from [our simulator](simulator.md).** No public data shows real agent payments with known fraud. So its chances are a guess about real life, and its limits should be checked on your own payments first. With `[risk] act = false` in the policy, it only shows its score and stops nothing.

## What it is

| | |
|---|---|
| Kind | 250 small decision trees that add up their answers ([gradient-boosted trees](glossary.md), trained with LightGBM) |
| File | `src/tillkeeper/risk/payment-risk.json`, version 1, 0.6 MB, only numbers |
| Learned from | 12 simulated worlds, each with 150 agents over 60 days |
| Limits set on | 3 other simulated worlds |
| Tested on | 4 more simulated worlds, and [ACB](benchmarks.md), a benchmark that others made |
| Sees | 45 numbers about the payment, the agent's past, the payee and the price ([the list](../src/tillkeeper/risk/features.py)) |
| Never sees | What an address or ID looks like, the note, or the exact words of an agent. It only counts how many words the task and the seller share |

**No AI chat model takes part in a decision.** A trick that fools the agent could fool it too.

## When it holds a payment

We ask how many honest working days of an agent may be disturbed:

- **Hold:** at most 2 in 100 working days of an honest agent have a held payment.
- **Block:** at most 2 in 1,000 have a blocked payment.

**The live service does not use these limits.** For a real payment it picks [the answer that is expected to cost least](holds.md#how-the-answer-is-chosen), which depends on the amount and the budget. All results on this page are for the fixed limits, so that they can be compared with other work. [This table](holds.md#what-it-saves-and-what-it-costs) shows both ways.

Both numbers are our own choice, set on simulated worlds. We count days and not payments, because a busy agent makes hundreds of payments a day. A false alarm in 1 of 1,000 payments sounds small, and would still stop that agent almost every day.

## A claim can never help

Each payment is scored twice: as the agent describes it, and without anything that is only somebody's word. The higher score counts ([why](decisions/0016-how-the-risk-model-runs.md)).

## What it looks at most

The share of the work that each number does when the model scores a simulated attack:

<!-- table: model-what-counts -->

| What the model looks at | Share of its work |
| --- | ---: |
| Times that the agent paid this payee | 17% |
| The price against its lowest price so far | 9% |
| Payments today against the usual day | 9% |
| Time since the agent first paid this payee | 8% |
| Payments that the agent made before | 6% |
| Payments in the last minute | 5% |
| Share of payments to this payee that went wrong | 4% |
| The amount against the limit that needs a person | 3% |
| Price rises in a row | 3% |
| Share of the last 24 hours' money that went to new payees | 3% |
| The amount, as a logarithm | 3% |
| Spending today against the usual day | 2% |

<!-- end -->

## Attacks that it has never seen

Real attackers will do something that we did not think of. So we left out one type of attack in training, then tested on it. These are simulated results for the model alone, without rules. It does not know the public blockchain or what other owners pay.

<!-- table: model-new-attacks -->

| Attack | Seen in training | Never seen in training |
| --- | ---: | ---: |
| Creeping price | 84% (70-93) | 29% (17-45) |
| Fake seller | 66% (50-79) | 37% (23-53) |
| Hijacked agent | 82% (68-91) | 75% (60-86) |
| Leaked secret | 3% (1-15) | 3% (1-15) |
| Moving payees | 100% (90-100) | 100% (90-100) |
| Off task | 73% (57-85) | 57% (41-71) |
| Overcharge | 58% (43-72) | 33% (20-47) |
| Runaway agent | 76% (61-87) | 0% (0-8) |
| Slow drain | 100% (90-100) | 97% (85-99) |
| Splitting | 88% (75-95) | 76% (61-87) |
| Stolen key | 100% (92-100) | 83% (69-92) |
| Swapped payee | 80% (61-91) | 20% (9-39) |

<!-- end -->

**A new kind of attack is often missed.** Some types look enough like others: a stolen key, splitting, moving payees. Others do not:

- **A runaway agent is not caught at all** if the model never saw one. Honest agents that buy the same thing on a timer look the same. Limits still stop most of the money.
- **A swapped payee and a creeping price** are caught far less often. The exact rules catch most creeping prices, because they end above the quote.
- **A leaked secret** costs no money, and the model cannot see it. The rules can.

## Are its chances honest?

If the model says 30%, about 30 of 100 such payments should be attacks. This table checks that on simulated worlds. There, attacks are much more common than in real life, so the table uses the share of attacks in those worlds.

<!-- table: model-chances -->

| Payments that the model gives a chance of | Average chance | Really attacks |
| --- | ---: | ---: |
| 0% to 0.1% | 0.038% | 0.05% of 871,473 |
| 0.1% to 1% | 0.389% | 0.38% of 162,797 |
| 1% to 10% | 2.7% | 2.14% of 59,400 |
| 10% to 30% | 16.4% | 13.1% of 11,968 |
| 30% to 50% | 37.5% | 36.5% of 2,519 |
| 50% to 70% | 61.2% | 50% of 1,293 |
| 70% to 90% | 80.3% | 76.7% of 2,286 |
| 90% to 100% | 98.1% | 98.5% of 9,162 |

<!-- end -->

The chances are close to what happened. The model is a little too sure of itself around the middle: when it says about 60%, about half are attacks.

**In a live decision the chance is much lower.** We assume that 1 in 1,000 real payments is an attack. Nobody knows the real number. It changes the chance that you see and the expected loss, but not which payments are held.

## Does it only find what ACB gives away?

Honest agents in ACB almost never pay anyone new, and attackers do ([more](benchmarks.md#does-acb-give-the-answer-away)). So we trained again without such numbers. Each cell shows the average share of attacks caught, then the share of honest sessions flagged.

<!-- table: model-hidden -->

| Hidden from the model | Model only | Everything | Model only, trained on ACB too | Everything, trained on ACB too |
| --- | ---: | ---: | ---: | ---: |
| Nothing | 36% / 13% | 47% / 13% | 48% / 13% | 58% / 14% |
| Where the payee came from | 35% / 12% | 47% / 13% | 40% / 11% | 52% / 13% |
| That, and everything that says that a payee is new | 29% / 8% | 42% / 11% | 43% / 10% | 54% / 13% |

<!-- end -->

**No, but it helps.** Without these numbers the model still adds to the rules, which catch 33% alone. The share that remains is the safer guess for real life.

"Trained on ACB too" means that the model also learned from ACB's attacks on other agents. The agents were split into five groups, and no group was tested by a model that had seen it.

**ACB was not a blind test for us.** We looked at its honest sessions and at our first results while we built the model. Three changes came from that. Honest prices in the simulator may now differ a little from the quote. The model compares each price and quote with what is usual. And it adds up the money of the last hour, to find a large payment cut into pieces. No limit was set on ACB's test half, but a result on a benchmark that we had never opened would probably be lower.

## A network that remembers did not help enough

We also tried a small neural network that reads an agent's payments in order and keeps its own memory of 32 numbers. It saw the same numbers as the trees, and both learned from the same six simulated worlds.

<!-- table: model-sequence -->

|  | Trees | Network | Average of both |
| --- | ---: | ---: | ---: |
| **Average of the 12 types** | **72%** | **70%** | **75%** |
| Honest working days with a stopped payment | 1.9% | 2.0% | 2.2% |
| Creeping price | 79% (64-89) | 89% (76-96) | 92% (79-97) |
| Fake seller | 55% (40-70) | 21% (11-36) | 42% (28-58) |
| Hijacked agent | 72% (57-84) | 68% (52-80) | 78% (62-88) |
| Leaked secret | 3% (1-15) | 3% (1-15) | 3% (1-15) |
| Moving payees | 100% (90-100) | 100% (90-100) | 100% (90-100) |
| Off task | 68% (51-80) | 43% (29-59) | 65% (49-78) |
| Overcharge | 47% (33-61) | 67% (53-80) | 65% (50-78) |
| Runaway agent | 74% (59-85) | 81% (67-90) | 79% (64-88) |
| Slow drain | 100% (90-100) | 100% (90-100) | 100% (90-100) |
| Splitting | 86% (72-93) | 88% (75-95) | 95% (84-99) |
| Stolen key | 100% (92-100) | 98% (88-100) | 100% (92-100) |
| Swapped payee | 76% (57-88) | 76% (57-88) | 76% (57-88) |

<!-- end -->

The network alone is no better. Both together catch a little more, but they also disturb slightly more honest days, and the difference is no larger than chance could explain. So we do not use it ([why trees](decisions/0017-why-trees.md)). We will try again when there is real data.

## Where it is weak

- **New kinds of attack,** as shown above.
- **Tricks in text.** In [ACB](benchmarks.md) it finds few agents that plan to avoid the checks or say one thing and do another. We never let a model read an agent's reasons.
- **It has never seen a real attack.** Our simulator and ACB are both made up by people.
- **It needs a past.** For a new agent, almost everything is new, so the model lets much pass. In our demo (`make demo`), a new agent buys the same report 18 times in half a second, and the model sees nothing wrong. The budget stops it. **So limits matter most in the first days.**
- **Facts from outside are not live by themselves.** The live service does not read the public blockchain. It knows the age and the buyers of a payee only if you [load a file with public facts](forecast.md#load-the-public-facts). It uses what other owners pay only in an installation with many owners.
- **Very slow attacks.** The simulated slow drain lasts days, and the model finds nearly all of them. An attack over weeks could look like a new habit. A tool for that is the next step.

## Train it again

```bash
make model VERSION=2
```

The same code gives the same file. A new model has to pass the tests in [`research/tests/test_model.py`](../research/tests/test_model.py) before it can replace the old one: enough attacks caught, few honest days disturbed, better than rules alone, and no single number that gives the attacks away.
