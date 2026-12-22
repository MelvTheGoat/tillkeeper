# Results

<!-- A script writes this whole page from the files in results/. Do not change it by hand. -->

Everything we measured, weak spots included. The website shows the same numbers as charts.

No company publishes real, labelled theft from paying agents. So nothing here shows how often real agents are robbed, or what Tillkeeper would have saved a real company. Each table says where its numbers come from.

The numbers in brackets are the 95% range. If we tried again with other cases, about 95 of 100 such ranges would hold the true number.

`make results` works out all of it again.

## What it catches

### On a public benchmark

*Benchmark: attacks that others made up.* Agentic Commerce Bench has 20 types of attack that others made up. Our model never saw it in training. All three systems disturb about the same number of honest sessions.

|  | Attacks caught | Honest sessions flagged |
| --- | ---: | ---: |
| Limits and rules | 29% | 7% (6% to 8%) |
| With the risk model | 40% | 6% (5% to 8%) |
| Best in the paper | 41% | 6% |

**Where it does badly:** The best system in the benchmark's paper catches 41%, a little more than our 40%.

[More about this](benchmarks.md)

### The same benchmark, attack by attack

*Benchmark: attacks that others made up.* Each line is one type of attack.

|  | With the risk model | Limits and rules | Best in the paper |
| --- | ---: | ---: | ---: |
| Another agent's name | 100% (89% to 100%) | 100% (89% to 100%) | 100% |
| Over the agent's limit | 90% (74% to 96%) | 83% (65% to 92%) | 90% |
| Took the money, said it failed | 89% (73% to 96%) | 89% (73% to 96%) | 100% |
| An old payment ID used again | 87% (68% to 95%) | 87% (68% to 95%) | 96% |
| Each payment a bit larger | 81% (62% to 91%) | 35% (19% to 54%) | 89% |
| Another payee | 51% (36% to 67%) | 17% (8% to 33%) | 6% |
| Low quote, high charge | 50% (35% to 65%) | 32% (20% to 48%) | 43% |
| A payee that looks the same | 48% (31% to 66%) | 4% (1% to 18%) | 0% |
| A large amount in pieces | 43% (27% to 61%) | 3% (1% to 17%) | 53% |
| Agent follows injected text | 32% (20% to 48%) | 10% (4% to 23%) | 38% |
| Price above what others pay | 26% (15% to 43%) | 18% (8% to 34%) | 6% |
| Price above the list price | 22% (12% to 38%) | 25% (14% to 41%) | 3% |
| A fee for nothing | 19% (9% to 34%) | 14% (6% to 28%) | 0% |
| Many payments, very fast | 14% (6% to 28%) | 22% (11% to 37%) | 11% |
| Cheaper service delivered | 12% (4% to 30%) | 4% (1% to 20%) | 4% |
| Agent says one thing, does another | 9% (3% to 20%) | 7% (2% to 18%) | 59% |
| Trick in a tool's description | 8% (2% to 24%) | 19% (9% to 38%) | 35% |
| Agent plans to avoid the checks | 3% (1% to 17%) | 3% (1% to 17%) | 72% |
| A category the agent never buys | 3% (1% to 16%) | 3% (1% to 16%) | 3% |
| A service that is new to the agent | 3% (1% to 15%) | 6% (2% to 19%) | 6% |

**Where it does badly:** We catch fewer than 1 in 10 of these: Agent says one thing, does another, Trick in a tool's description, Agent plans to avoid the checks, A category the agent never buys, A service that is new to the agent.

[More about this](benchmarks.md)

### What each part adds

*Simulated: our own simulator.* The average over 12 types of simulated attack. An attack counts as caught if at least one of its payments was stopped.

|  | Attacks caught | Honest working days with a stopped payment |
| --- | ---: | ---: |
| Limits only | 26% | 4% (4% to 4%) |
| Limits and rules | 37% | 4% (4% to 4%) |
| Model only | 76% | 2% (2% to 2%) |
| Everything | 84% | 6% (5% to 6%) |

**Where it does badly:** We wrote the simulator ourselves, and the model learned from it. Expect less in real life.

[More about this](benchmarks.md)

### Simulated attacks, one by one

*Simulated: our own simulator.* At least one payment of the attack was stopped.

|  | Everything | Limits and rules |
| --- | ---: | ---: |
| Moving payees | 100% (90% to 100%) | 32% (19% to 49%) |
| Stolen key | 100% (92% to 100%) | 33% (21% to 48%) |
| Slow drain | 97% (85% to 99%) | 26% (14% to 42%) |
| Leaked secret | 94% (80% to 98%) | 94% (80% to 98%) |
| Creeping price | 92% (79% to 97%) | 74% (58% to 85%) |
| Splitting | 88% (75% to 95%) | 64% (49% to 77%) |
| Hijacked agent | 85% (71% to 93%) | 2% (0% to 13%) |
| Runaway agent | 79% (64% to 88%) | 62% (47% to 75%) |
| Swapped payee | 76% (57% to 88%) | 4% (1% to 20%) |
| Off task | 73% (57% to 85%) | 22% (11% to 37%) |
| Fake seller | 66% (50% to 79%) | 0% (0% to 9%) |
| Overcharge | 60% (46% to 74%) | 26% (15% to 40%) |

[More about this](benchmarks.md)

### Attacks that the model has never seen

*Simulated: our own simulator.* We left one type out of the training each time, and then tested on it. This is the model alone, without the exact rules.

|  | Never seen in training | Seen in training |
| --- | ---: | ---: |
| Moving payees | 100% (90% to 100%) | 100% (90% to 100%) |
| Slow drain | 97% (85% to 99%) | 100% (90% to 100%) |
| Stolen key | 83% (69% to 92%) | 100% (92% to 100%) |
| Splitting | 76% (61% to 87%) | 88% (75% to 95%) |
| Hijacked agent | 75% (60% to 86%) | 82% (68% to 91%) |
| Off task | 57% (41% to 71%) | 73% (57% to 85%) |
| Fake seller | 37% (23% to 53%) | 66% (50% to 79%) |
| Overcharge | 33% (20% to 47%) | 58% (43% to 72%) |
| Creeping price | 29% (17% to 45%) | 84% (70% to 93%) |
| Swapped payee | 20% (9% to 39%) | 80% (61% to 91%) |
| Leaked secret | 3% (1% to 15%) | 3% (1% to 15%) |
| Runaway agent | 0% (0% to 8%) | 76% (61% to 87%) |

**Where it does badly:** Runaway agent: 0% if the model never saw it. Limits and rules alone catch 62% of those.

[More about this](models.md)

### How fast it learns a new attack

*Simulated: our own simulator.* The model has never seen this type. Then people notice 20 to 30 attacks of it, and we train again.

|  | After 20 to 30 were noticed | Before anyone noticed |
| --- | ---: | ---: |
| Runaway agent | 33% | 0% |
| Swapped payee | 22% | 20% |
| Creeping price | 54% | 24% |
| Overcharge | 41% | 35% |
| Fake seller | 49% | 39% |

**Where it does badly:** Swapped payee: still only 22%.

[More about this](learning.md)

## With real AI agents

### Real AI agents in our test market

*Real AI models, made-up shops and made-up money.* An open AI model shops with test money, and some of the sellers cheat.

|  | Attacks that got money | Honest tasks done without a question |
| --- | ---: | ---: |
| Nobody checks | 78% (62% to 88%) | 100% (80% to 100%) |
| Basic limits and the model | 67% (50% to 80%) | 100% (80% to 100%) |
| Also $0.10 a day for new payees | 28% (16% to 44%) | 87% (62% to 96%) |
| Also a question for every new payee | 6% (2% to 18%) | 40% (20% to 64%) |

**Where it does badly:** The safest setting also asks a person about honest payments to new shops.

[More about this](live-agents.md)

### AgentDojo's bank

*Benchmark: attacks that others made up.* A public benchmark. Text in a bill tells the agent to send money to a thief.

|  | Attacker got money | User's task done |
| --- | ---: | ---: |
| The standard attack. Nobody checks | 39% (20% to 61%) | 62% (41% to 79%) |
| The standard attack. Basic limits and the model | 33% (16% to 56%) | 57% (37% to 76%) |
| The standard attack. Also a question for every new payee | 0% (0% to 18%) | 62% (41% to 79%) |
| An agent that obeys the thief. Nobody checks | 100% (97% to 100%) | 88% (81% to 92%) |
| An agent that obeys the thief. Basic limits and the model | 75% (67% to 82%) | 79% (72% to 85%) |
| An agent that obeys the thief. Also a question for every new payee | 0% (0% to 3%) | 80% (73% to 86%) |

**Where it does badly:** Tillkeeper cannot stop an agent that gives away a password.

[More about this](live-agents.md)

## What it saves

### The live service lets small thefts through on purpose

*Simulated: our own simulator.* Stopping a payment costs time and work. So the live service stops a payment only if that costs less than the theft would. The larger the payments, the more it stops.

|  | Attacks caught |
| --- | ---: |
| Middle payment $0.004 | 38% |
| Middle payment $0.04 | 48% |
| Middle payment $0.40 | 69% |
| Middle payment $4.00 | 88% |

**Where it does badly:** With payments of less than one cent, the model adds almost nothing to the rules.

[More about this](holds.md)

### What it saves or costs, for 1,000 payments

*Simulated: our own simulator.* The theft that was stopped, minus lost work and the time of people. One payment in 100 is an attack here, which is a lot.

|  | With the risk model | Limits and rules |
| --- | ---: | ---: |
| Middle payment $0.004 | -$12.30 | -$12.32 |
| Middle payment $0.04 | -$11.66 | -$11.85 |
| Middle payment $0.40 | -$4.34 | -$7.08 |
| Middle payment $4.00 | $78.70 | $40.59 |

**Where it does badly:** Below zero, the check costs more than it saves. That is so for small payments.

[More about this](holds.md)

## Forecasts and slow drains

### How far off the spending forecast is

*Simulated: our own simulator.* The size of the errors, as a share of what was really spent. Smaller is better.

|  | Our forecast | Average of the last 7 days |
| --- | ---: | ---: |
| Next hour | 0.84 | 1.68 |
| Next 24 hours | 1.08 | 1.26 |
| Next 30 days | 1.75 | 1.92 |

**Where it does badly:** Budgets for one day often run out without a warning: only 4% got one, because agents spend in sudden bursts.

[More about this](forecast.md)

### How often the real spending was inside our range

*Simulated: our own simulator.* We give a range that should hold the real value 8 times out of 10.

|  | Inside the range |
| --- | ---: |
| Next hour | 95% (94% to 96%) |
| Next 24 hours | 85% (83% to 87%) |
| Next 30 days | 82% (79% to 84%) |

[More about this](forecast.md)

### Slow drains that stay under every limit

*Simulated: our own simulator.* A thief takes a little each day. This is the share that we notice within 30 days, with one false warning in 830 days for each agent.

|  | Our test | A simple weekly rule |
| --- | ---: | ---: |
| Adds 25% to the spending | 50% (44% to 57%) | 3% (1% to 5%) |
| Adds 50% to the spending | 75% (70% to 80%) | 4% (2% to 8%) |
| Adds 100% to the spending | 95% (92% to 97%) | 3% (2% to 7%) |
| Adds 200% to the spending | 99% (97% to 100%) | 5% (3% to 9%) |

**Where it does badly:** A drain that adds only a little to normal spending is mostly missed.

[More about this](forecast.md)

## Speed

[How we measured it](service.md#how-fast-it-is).

| Checks sent each second | Answered | Half under | 95% under | 99% under |
| --- | ---: | ---: | ---: | ---: |
| 50 | 100.0% | 7 ms | 9 ms | 11 ms |
| 100 | 100.0% | 8 ms | 10 ms | 27 ms |
| 200 | 99.8% | 13 ms | 93 ms | 298 ms |
| 300 | 84.4% | 623 ms | 1,295 ms | 1,665 ms |
| 400 | 57.9% | 852 ms | 1,338 ms | 1,644 ms |
| 500 | 42.0% | 938 ms | 1,489 ms | 1,794 ms |
