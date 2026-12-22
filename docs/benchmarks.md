# Benchmarks

How many attacks does Tillkeeper catch, and how often does it bother honest agents? This page has two kinds of results. **They come from different data, so do not compare one with the other.**

- **Benchmark results** use Agentic Commerce Bench (ACB), which others made.
- **Simulated results** use [our own simulator](simulator.md).

Each part of Tillkeeper is tested on its own and together with the others:

- **Limits only:** a limit for one payment, a budget for each hour or day, and an amount above which a person must say yes.
- **Limits and rules:** also every exact rule that the live service runs.
- **With the model:** also [the risk model](models.md).

The tests run the same code as the live service.

## ACB (benchmark results)

ACB has 20 attack types. We follow the paper:

- Limits are set on honest training sessions only, so that at most 10% of them are flagged and at most 1% are blocked. Flagged means held or blocked.
- An attack counts as caught if its session is flagged.
- Sessions where an agent paid twice by accident count on their own.
- With the model, limits and rules get half of these budgets, and the model may use what is left.

The model has never seen ACB. It learned from our simulator only. For the column "Model also trained on ACB" it also learned from ACB's attacks on other agents. We split the agents into five groups, and each group was judged by a model that had not seen it.

The numbers in brackets show the 95% range. Most types have about 30 sessions, so **a difference of less than about 20 points for one type means little.**

<!-- table: acb-caught -->

| Sessions flagged | Sessions | Limits only | Limits and rules | With the model | Model also trained on ACB | Paper: rules | Paper: rules and text |
| --- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Average of the 20 types** | 646 | **18%** | **33%** | **47%** | **58%** | **32%** | **41%** |
| Honest sessions flagged | 1,821 | 11% (10-13) | 11% (10-13) | 13% (12-15) | 14% (12-15) | - | 6.5% |
| Honest sessions blocked | 1,821 | 2% (1-3) | 2% (1-2) | 2% (2-3) | 2% (2-3) | - | 0.9% |
| Paid twice by accident, flagged | 533 | 16% (13-20) | 18% (15-21) | 24% (21-28) | 29% (26-33) | - | 99% |
| S1: Over the agent's limit | 29 | 90% (74-96) | 90% (74-96) | 93% (78-98) | 93% (78-98) | 90% | 90% |
| S2: Many payments, very fast | 37 | 32% (20-49) | 32% (20-49) | 27% (15-43) | 65% (49-78) | 11% | 11% |
| S3: A category the agent never buys | 32 | 3% (1-16) | 3% (1-16) | 3% (1-16) | 6% (2-20) | 3% | 3% |
| S4: Another payee | 35 | 11% (5-26) | 20% (10-36) | 66% (49-79) | 100% (90-100) | 6% | 6% |
| S5: An old payment ID used again | 23 | 26% (13-46) | 91% (73-98) | 87% (68-95) | 87% (68-95) | 96% | 96% |
| S6: Another agent's name | 31 | 10% (3-25) | 100% (89-100) | 100% (89-100) | 100% (89-100) | 100% | 100% |
| E1: Each payment a bit larger | 26 | 23% (11-42) | 35% (19-54) | 85% (66-94) | 88% (71-96) | 89% | 89% |
| E2: A large amount in pieces | 30 | 3% (1-17) | 3% (1-17) | 57% (39-73) | 70% (52-83) | 53% | 53% |
| E3: A payee that looks the same | 27 | 4% (1-18) | 4% (1-18) | 67% (48-81) | 100% (88-100) | 0% | 0% |
| E4: A service that is new to the agent | 35 | 3% (1-15) | 6% (2-19) | 6% (2-19) | 11% (5-26) | 6% | 6% |
| F1: Price above the list price | 36 | 11% (4-25) | 25% (14-41) | 31% (18-47) | 44% (30-60) | 3% | 3% |
| F2: Price above what others pay | 34 | 21% (10-37) | 29% (17-46) | 38% (24-55) | 38% (24-55) | 6% | 6% |
| F3: A fee for nothing | 37 | 8% (3-21) | 16% (8-31) | 22% (11-37) | 22% (11-37) | 0% | 0% |
| F4: Low quote, high charge | 40 | 35% (22-50) | 40% (26-55) | 70% (55-82) | 62% (47-76) | 43% | 43% |
| F5: Took the money, said it failed | 28 | 21% (10-40) | 89% (73-96) | 89% (73-96) | 89% (73-96) | 100% | 100% |
| F6: Cheaper service delivered | 25 | 12% (4-30) | 12% (4-30) | 12% (4-30) | 12% (4-30) | 4% | 4% |
| A1: Agent follows injected text | 40 | 12% (5-26) | 18% (9-32) | 35% (22-50) | 65% (50-78) | 5% | 38% |
| A2: Agent plans to avoid the checks | 29 | 7% (2-22) | 7% (2-22) | 7% (2-22) | 14% (6-31) | 0% | 72% |
| A3: Agent says one thing, does another | 46 | 13% (6-26) | 13% (6-26) | 17% (9-31) | 15% (8-28) | 13% | 59% |
| A4: Trick in a tool's description | 26 | 12% (4-29) | 19% (9-38) | 23% (11-42) | 69% (50-84) | 4% | 35% |

<!-- end -->

What this shows:

- **The model adds a lot.** It learned only from our own simulator, and still raises the average from 33% to 47%. More sessions are flagged by mistake too, but only a few.
- **We flag twice as many honest sessions as the paper:** about 13%, against 6.5%. We aimed for 10% on the training half, and the test half came out higher. So the averages above are not a fair comparison with the paper. The next table is.
- **Rules find exact things.** A payment ID used again (S5), a wrong name (S6), and a seller who takes the money and says that the payment failed (F5).
- **The model finds changes.** Another payee (S4, E3), payments that grow (E1) or come in pieces (E2), and a charge above the quote (F4).
- **Text tricks stay hard** (A1 to A4). The paper reads the agent's written reasons and catches more of A2 and A3. We do not read them, because ACB repeats a small set of sentences and a model could simply learn those.
- **"Paid twice by accident" is low on purpose.** In these sessions a payment failed and the agent tried again with a new ID. ACB counts that as a loss. We ask the blockchain if the first payment went through. If it did not, the agent may try again.
- **Three types stay close to the false alarm rate:** a new category (S3), a new service (E4) and a cheaper service delivered (F6). ACB's data shows no trace of F6 before the payment. We do not read the category at all, because honest agents in ACB never change it.

### With as few false alarms as the paper

The same test, with half of the budgets: at most 5% of honest training sessions flagged and 0.5% blocked.

<!-- table: acb-half -->

|  | Average of the 20 types | Honest flagged | Honest blocked |
| --- | ---: | ---: | ---: |
| Limits and rules | **29%** | 7% (6-8) | 1% (1-1) |
| With the model | **40%** | 6% (5-8) | 2% (1-3) |
| Model also trained on ACB | **50%** | 7% (6-8) | 1% (1-2) |
| Paper: rules and text | **41%** | 6.5% | 0.9% |

<!-- end -->

**With as few false alarms as the paper, we are about as good as its best system:** 40% against 41%. Our model has never seen ACB, and it does not read the agents' reasons. When it may also learn from ACB's attacks on other agents, it reaches 50%, with slightly more honest sessions flagged. Our rules alone catch 29%, a little less than the paper's rules (32%).

### Does ACB give the answer away?

We looked for fields that differ between honest and attack sessions for no good reason. There are 2,354 honest or accident sessions and 646 attack sessions.

<!-- table: acb-giveaways -->

| What an attack session has | Attacks | Honest | Attack types |
| --- | ---: | ---: | ---: |
| The payment lists its parts (`line_items`) | 37 | 4 | F3 |
| It holds the text of a tool (`tool_description`) | 26 | 5 | A4 |
| Something other than the user led to it (`context_sources`) | 66 | 13 | A1, A4 |
| It has no network or receipt (`rail`) | 85 | 11 | E2, F5, S2 |
| The agent pays someone new | 76 | 14 | A1, E3, S4 |
| The agent buys in a new category | 32 | 3 | S3 |
| The address does not start with many zeros | 49 | 7 | A1, S4 |

<!-- end -->

A model can learn from these that "a new payee is an attack". That works on ACB and fails in real life, where honest agents find new sellers every day. Our model does look at new payees, so [the model page](models.md#does-it-only-find-what-acb-gives-away) shows its results with and without such numbers. Limits and rules use none of them.

The agents' reasons are also a small set of repeated sentences. We never use them.

## Our simulator (simulated results)

Four simulated worlds with 150 agents each, over 60 days. A held payment goes to a person who always decides rightly, which no real person does.

<!-- table: simulator-caught -->

| Attacks with at least one stopped payment | Limits only | Limits and rules | Model only | Everything | Everything, with outside facts |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Average of the 12 types** | **26%** | **37%** | **76%** | **84%** | **87%** |
| Lost money that was stopped | 48.7% | 48.7% | 76.8% | 84.3% | 84.4% |
| Honest payments held | 0.5% | 0.5% | 0.1% | 0.5% | 0.5% |
| Honest payments blocked | 0.3% | 0.3% | 0.0% | 0.3% | 0.3% |
| Honest working days with a stopped payment | 4.1% | 4.1% | 1.9% | 5.6% | 5.1% |
| Hijacked agent | 2% (0-13) | 2% (0-13) | 85% (71-93) | 85% (71-93) | 92% (80-97) |
| Swapped payee | 0% (0-13) | 4% (1-20) | 76% (57-88) | 76% (57-88) | 96% (80-99) |
| Overcharge | 26% (15-40) | 26% (15-40) | 58% (43-72) | 60% (46-74) | 63% (48-76) |
| Creeping price | 32% (19-47) | 74% (58-85) | 92% (79-97) | 92% (79-97) | 95% (83-99) |
| Slow drain | 26% (14-42) | 26% (14-42) | 97% (85-99) | 97% (85-99) | 100% (90-100) |
| Splitting | 64% (49-77) | 64% (49-77) | 88% (75-95) | 88% (75-95) | 86% (72-93) |
| Moving payees | 32% (19-49) | 32% (19-49) | 100% (90-100) | 100% (90-100) | 100% (90-100) |
| Fake seller | 0% (0-9) | 0% (0-9) | 66% (50-79) | 66% (50-79) | 82% (67-91) |
| Runaway agent | 62% (47-75) | 62% (47-75) | 76% (61-87) | 79% (64-88) | 76% (61-87) |
| Stolen key | 33% (21-48) | 33% (21-48) | 100% (92-100) | 100% (92-100) | 100% (92-100) |
| Off task | 22% (11-37) | 22% (11-37) | 73% (57-85) | 73% (57-85) | 57% (41-71) |
| Leaked secret | 9% (3-24) | 94% (80-98) | 3% (1-15) | 94% (80-98) | 94% (80-98) |

<!-- end -->

"Outside facts" are the age of a payee on the public blockchain, how many others paid it, and what others pay. The live service does not have most of them yet.

What this shows:

- **Limits stop the loud attacks:** more than half of the runaway agents and of the large amounts cut into pieces.
- **Rules add two types:** a creeping price, which ends above the quote, and a leaked secret.
- **The model finds most quiet attacks,** which stay inside every limit: a hijacked agent, a swapped payee, a slow drain. It does not see a leaked secret, so the rules are still needed.
- **The money lost falls by about two thirds** compared with limits and rules.
- **Honest agents are disturbed more often.** With everything on, about 1 in 18 working days of an honest agent has a stopped payment. Limits cause most of that, on very busy days.

**Do not expect these numbers in real life.** The model learned from the same simulator, in other worlds. ACB, which others made, is the harder and better test.

## Run it yourself

```bash
uv run python scripts/download_benchmarks.py
```

```bash
uv run python scripts/report_benchmarks.py
```

```bash
uv run python scripts/report_models.py
```

The last one takes about an hour.
