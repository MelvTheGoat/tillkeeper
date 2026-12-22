# Benchmarks

How many attacks does Tillkeeper catch, and how often does it bother honest agents? This page has two kinds of results. **They come from different data, so do not compare one with the other.**

- **Benchmark results** use Agentic Commerce Bench (ACB), which others made.
- **Simulated results** use [our own simulator](simulator.md).

So far these are the results of limits and exact rules. The risk models come next, and they have to beat these numbers.

- **Limits only:** a limit for one payment, a budget for each hour or day, and an amount above which a person must say yes.
- **Limits and rules:** also every exact rule that the live service runs. The test runs the same code.

## ACB (benchmark results)

ACB has 20 attack types. We follow the paper:

- Limits are set on honest training sessions only, so that at most 10% of them are flagged and at most 1% are blocked. Flagged means held or blocked.
- An attack counts as caught if its session is flagged.
- Sessions where an agent paid twice by accident count on their own.

The numbers in brackets show the 95% range. Most types have about 30 sessions, so **a difference of less than about 20 points for one type means little.**

<!-- table: acb-caught -->

| Sessions flagged | Sessions | Limits only | Limits and rules | Paper: rules | Paper: rules and text |
| --- | ---: | ---: | ---: | ---: | ---: |
| **Average of the 20 types** | 646 | **18%** | **33%** | **32%** | **41%** |
| Honest sessions flagged | 1,821 | 11% (10-13) | 11% (10-13) | - | 6.5% |
| Honest sessions blocked | 1,821 | 2% (1-3) | 2% (1-2) | - | 0.9% |
| Paid twice by accident, flagged | 533 | 16% (13-20) | 18% (15-21) | - | 99% |
| S1: Over the agent's limit | 29 | 90% (74-96) | 90% (74-96) | 90% | 90% |
| S2: Many payments, very fast | 37 | 32% (20-49) | 32% (20-49) | 11% | 11% |
| S3: A category the agent never buys | 32 | 3% (1-16) | 3% (1-16) | 3% | 3% |
| S4: Another payee | 35 | 11% (5-26) | 20% (10-36) | 6% | 6% |
| S5: An old payment ID used again | 23 | 26% (13-46) | 91% (73-98) | 96% | 96% |
| S6: Another agent's name | 31 | 10% (3-25) | 100% (89-100) | 100% | 100% |
| E1: Each payment a bit larger | 26 | 23% (11-42) | 35% (19-54) | 89% | 89% |
| E2: A large amount in pieces | 30 | 3% (1-17) | 3% (1-17) | 53% | 53% |
| E3: A payee that looks the same | 27 | 4% (1-18) | 4% (1-18) | 0% | 0% |
| E4: A service that is new to the agent | 35 | 3% (1-15) | 6% (2-19) | 6% | 6% |
| F1: Price above the list price | 36 | 11% (4-25) | 25% (14-41) | 3% | 3% |
| F2: Price above what others pay | 34 | 21% (10-37) | 29% (17-46) | 6% | 6% |
| F3: A fee for nothing | 37 | 8% (3-21) | 16% (8-31) | 0% | 0% |
| F4: Low quote, high charge | 40 | 35% (22-50) | 40% (26-55) | 43% | 43% |
| F5: Took the money, said it failed | 28 | 21% (10-40) | 89% (73-96) | 100% | 100% |
| F6: Cheaper service delivered | 25 | 12% (4-30) | 12% (4-30) | 4% | 4% |
| A1: Agent follows injected text | 40 | 12% (5-26) | 18% (9-32) | 5% | 38% |
| A2: Agent plans to avoid the checks | 29 | 7% (2-22) | 7% (2-22) | 0% | 72% |
| A3: Agent says one thing, does another | 46 | 13% (6-26) | 13% (6-26) | 13% | 59% |
| A4: Trick in a tool's description | 26 | 12% (4-29) | 19% (9-38) | 4% | 35% |

<!-- end -->

What this shows:

- **Rules find exact things.** A payment ID used again (S5), a wrong name (S6), and a seller who takes the money and says that the payment failed (F5).
- **Rules miss most of the rest.** A new payee (S4, E3), a high price (F1 to F3) and a trick in a text (A1 to A4) break no exact rule.
- **On average the paper's rules are better than ours.** They catch about as many attacks, but flag fewer honest sessions: 6.5%, against our 11%. We aimed for 10% on the training half, and the test half came out a little higher.
- **We do much worse on slow and split payments** (E1 and E2). The paper has rules that watch a series of payments. We leave that to the risk models.
- **"Paid twice by accident" is low on purpose.** In these sessions a payment failed and the agent tried again with a new ID. ACB counts that as a loss. We ask the blockchain if the first payment went through. If it did not, the agent may try again.
- **F6 cannot be caught before paying.** The seller delivers a cheaper service, and ACB's data shows no trace of it beforehand. The few flagged sessions are false alarms.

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

A model can learn from these that "a new payee is an attack". That works on ACB and fails in real life, where honest agents find new sellers every day. So when our models are ready, we will show their results with and without such fields. Limits and rules use none of them.

The agents' reasons are also a small set of repeated sentences. We never use them.

## Our simulator (simulated results)

Four simulated worlds with 150 agents each, over 60 days. A held payment goes to a person who always decides rightly, which no real person does.

<!-- table: simulator-caught -->

| Attacks with at least one stopped payment | Limits only | Limits and rules |
| --- | ---: | ---: |
| **Average of the 12 types** | **24%** | **35%** |
| Honest payments held | 0.4% | 0.4% |
| Honest payments blocked | 0.3% | 0.3% |
| Lost money that was stopped | 46.2% | 46.3% |
| Hijacked agent | 2% (0-10) | 2% (0-10) |
| Swapped payee | 0% (0-13) | 0% (0-13) |
| Overcharge | 24% (15-37) | 24% (15-37) |
| Creeping price | 27% (16-42) | 75% (61-85) |
| Slow drain | 13% (6-25) | 13% (6-25) |
| Splitting | 60% (45-73) | 60% (45-73) |
| Moving payees | 38% (25-54) | 38% (25-54) |
| Fake seller | 0% (0-10) | 0% (0-10) |
| Runaway agent | 61% (44-75) | 61% (44-75) |
| Stolen key | 28% (17-44) | 28% (17-44) |
| Off task | 31% (17-49) | 31% (17-49) |
| Leaked secret | 8% (3-21) | 92% (79-97) |

<!-- end -->

What this shows:

- **Limits stop the loud attacks:** more than half of the runaway agents and of the large amounts cut into pieces.
- **Rules add two types:** a creeping price, which ends above the quote, and a leaked secret.
- **Limits and rules miss a quiet attacker.** A hijacked agent, a swapped payee, a slow drain and a fake seller mostly stay inside every limit.
- **More than half of the lost money still goes out.**
- **Limits also stop honest payments,** mostly on very busy days.

## Run it yourself

```bash
uv run python scripts/download_benchmarks.py
```

```bash
uv run python scripts/report_benchmarks.py
```
