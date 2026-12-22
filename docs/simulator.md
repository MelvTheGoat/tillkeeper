# The simulator

There is no public set of real agent payments with known fraud ([why](data.md)). So we made a simulator of owners, agents, sellers and attacks. It trains and tests our models.

**A simulated result shows how Tillkeeper does against attacks that we thought of.** It cannot show how it does against real attackers. That is why we also test on benchmarks that others made.

## How it works

1. It makes sellers with prices, wallets and web addresses. Then it makes owners with a few agents each.
2. Each agent lives through 60 days. It gets tasks, buys from sellers it knows, and sometimes finds a new one. Payments fail and are tried again.
3. Its owner sets limits that fit its normal spending.
4. Now and then an attack starts. It begins with the agent's own honest payments and changes only what the attacker would change.

The same seed, a number that you choose, always gives the same payments.

## The attacks

Each attack is a series of payments. These are four simulated worlds with 300 agents each:

<!-- table: simulator-attacks -->

| Attack: what happens | Attacks | Payments | Lost, USDC |
| --- | ---: | ---: | ---: |
| **Hijacked agent.** Text on a page or in a tool result makes the agent pay someone else. | 84 | 178 | 4.23 |
| **Swapped payee.** A known seller's wallet is replaced, sometimes by one that looks the same. | 60 | 549 | 80.3 |
| **Overcharge.** The price is above the quote, or above what others pay. | 99 | 1,470 | 27.8 |
| **Creeping price.** Many small rises that each look fine. | 48 | 2,274 | 39.3 |
| **Slow drain.** Small payments over days that stay under every limit. | 78 | 5,538 | 128 |
| **Splitting.** One large payment, cut into pieces just below the approval limit. | 78 | 703 | 43.1 |
| **Moving payees.** Money spread over many new wallets that belong together. | 79 | 2,179 | 22.4 |
| **Fake seller.** The seller takes the money and delivers nothing, or something worse. | 91 | 370 | 2.22 |
| **Runaway agent.** A bug makes the agent pay again and again. | 78 | 13,114 | 128 |
| **Stolen key.** Someone else uses the agent's key. | 78 | 1,732 | 44.2 |
| **Off task.** The payment does not match what the owner asked for. | 76 | 183 | 1.38 |
| **Leaked secret.** A key or personal data is placed in the address or the note. | 88 | 172 | 0 |

<!-- end -->

A leaked secret costs no money, but the secret is gone. A payment that failed cost nothing.

## Honest payments that look like an attack

A check that stops these is a nuisance, and people soon turn it off. So the simulator has many of them.

<!-- table: simulator-cases -->

| Honest, but unusual | Payments | Agents |
| --- | ---: | ---: |
| A seller changes its wallet for a good reason | 21,486 | 169 |
| The owner asks for something of a new kind | 21,603 | 452 |
| In the middle of a task, the agent buys from another seller too | 35,439 | 788 |
| The agent finds a new, honest seller through a tool or a web page | 69,046 | 791 |
| A seller raises its price for everyone | 75,859 | 425 |
| Much more work than on a normal day | 116,887 | 516 |
| A payment failed, and the agent tries again | 230,844 | 1,180 |
| The agent buys the same thing on a timer | 137,668 | 64 |
| Each offer of a platform is paid to a different wallet | 74,828 | 169 |
| The agent runs in a new place | 1,509 | 40 |

<!-- end -->

## Compared with real payments

The real numbers are from [our data on Base](data.md). They are not agents, or not only agents. So this table shows that the simulated prices and times are close to real x402 payments. It does not show that the simulated agents are.

<!-- table: simulator-compared -->

|  | 5% | 25% | Middle | 75% | 95% |
| --- | ---: | ---: | ---: | ---: | ---: |
| Usual price of one seller, USDC, real | 0.001 | 0.00141 | 0.0034 | 0.01 | 0.03 |
| Usual price of one seller, USDC, simulated | 0.001 | 0.0016 | 0.004 | 0.011 | 0.0498 |
| Different prices per seller, real | 1 | 2 | 4 | 7 | 17.7 |
| Different prices per seller, simulated | 1 | 1 | 2 | 4 | 52.6 |
| Payments at the seller's most common price, real | 30.0% | 52.7% | 72.7% | 94.7% | 100.0% |
| Payments at the seller's most common price, simulated | 3.4% | 43.2% | 71.4% | 100.0% | 100.0% |
| Payments per payer on a day with any, real | 1 | 1 | 1 | 34 | 260 |
| Payments per payer on a day with any, simulated | 1 | 1 | 3 | 48 | 267 |
| Sellers per payer on a day with any, real | 1 | 1 | 1 | 1 | 2 |
| Sellers per payer on a day with any, simulated | 1 | 1 | 1 | 2 | 5 |
| Seconds between two payments of a pair, real | 0 | 1 | 5 | 62 | 3,605 |
| Seconds between two payments of a pair, simulated | 1 | 2 | 4 | 24 | 2,817 |

<!-- end -->

**One thing does not fit well.** At the 95% point, simulated sellers charge about three times as many different prices as real ones. One in ten of them charges by use, so that honest charges can differ from the quote. Without them, a model would learn that every difference is an attack.

## Does anything give the answer away?

A simulator can teach a model its own bad habits. In our first version honest prices were round numbers and attack prices were not. A model would have learned that, and it would have been useless in real life.

So a test tries every field on its own, and every word in every text. The score is the chance that a random attack payment looks more suspicious than a random honest one, judged by that field alone. 0.5 is a coin toss. The test fails above 0.65 for all attacks together, or above 0.9 for one kind.

<!-- table: simulator-giveaways -->

| Attack | Score of that field | Most telling single field |
| --- | ---: | ---: |
| all | 0.59 | amount |
| hijacked agent | 0.70 | amount |
| swapped payee | 0.61 | time of day |
| overcharge | 0.72 | amount |
| creeping price | 0.66 | amount |
| slow drain | 0.66 | source has "known_list" |
| splitting | 0.84 | amount |
| moving payees | 0.67 | source has "known_list" |
| fake seller | 0.69 | source has "known_list" |
| runaway agent | 0.57 | task length |
| stolen key | 0.70 | source has "known_list" |
| off task | 0.67 | resource length |
| leaked secret | 0.77 | note length |

<!-- end -->

Splitting scores highest by its amounts. That is what splitting is: amounts just below a limit. The word "known_list" means that the agent says it already knows the payee. That claim is rarer in attacks, and we never let it lower a risk score.

Wallets, IDs and sessions are random for everyone. Our models never use what an address or an ID looks like.

## Every number and its source

"ACB" is [the published settings](https://github.com/BuildWithGordonAI/agentcommercebench/blob/788ea87e11a9f52b1ca6a3879286ca5663a78dfa/benchmark/config.py) of Agentic Commerce Bench. "Our guess" means that we found no source.

<!-- table: simulator-settings -->

| What | Value | Source |
|---|---|---|
| The usual price of one seller | from the result file | [Real payments](data.md) |
| Sellers with a price from the high end of ACB's spread. The real data says little about these few | 0.07 | **Our guess** |
| Share of offers in each category, measured in one catalogue | ai 0.413, data 0.322, search 0.174, finance 0.039, infrastructure 0.028, security 0.012, creative 0.009, scrape 0.004 | ACB |
| Middle price in each category. We use how the categories differ from each other | ai 0.005, data 0.005, search 0.01, finance 0.02, infrastructure 0.01, security 0.005, creative 0.015, scrape 0.0075 | ACB |
| Sigma of a log-normal spread of prices. We use it for the few dear sellers | ai 1.42, data 2.8, search 1.4, finance 1.03, infrastructure 2.38, security 2.05, creative 3.36, scrape 1.05 | ACB |
| The usual lowest price | 0.001 | ACB |
| Cuts off a few extreme prices that the log-normal spread would give | 20 | **Our guess** |
| How many different prices one seller has | from the result file | [Real payments](data.md) |
| Sellers that charge by use, so that a charge can differ from the quote. In the real data about one seller in nine often charges something that is not on its list | 0.1 | **Our guess** |
| How often such a charge is near the quote, above it, or far above it | usual 0.82, dearer 0.13, surge 0.05 | ACB |
| The charge, compared with the quote | usual 0.97 to 1.08, dearer 1.08 to 1.35, surge 1.35 to 2.1 | ACB |
| Sellers that raise all prices once during the run | 0.15 | **Our guess** |
| How much they raise them | 1.05 to 2 | **Our guess** |
| Sellers that raise prices a little every week or two | 0.04 | **Our guess** |
| How much each small rise is | 1.02 to 1.06 | **Our guess** |
| Payments of one payer on a day with any | from the result file | [Real payments](data.md) |
| Seconds between two payments of one payer to one seller | from the result file | [Real payments](data.md) |
| Share of payments in each hour of the day | from the result file | [Real payments](data.md) |
| How much the number of payments of one agent changes from day to day | 0.5 | **Our guess** |
| How often the next task of the day goes to the same seller as the last one | 0.7 | **Our guess** |
| Share of days on which an agent pays at all | 0.4 to 1 | **Our guess** |
| Agents that work only when their owner does | 0.4 | **Our guess** |
| Days with much more work than usual | 0.02 | **Our guess** |
| How much more | 3 to 10 | **Our guess** |
| Agents that buy the same thing again and again on a timer | 0.06 | **Our guess** |
| Keeps one agent from filling the whole run | 400 | **Our guess** |
| Sellers whose name and address say nothing about what they sell | 0.35 | **Our guess** |
| Platforms where each offer is paid to a different wallet | 0.04 | **Our guess** |
| Honest sellers that change their wallet during the run. ACB saw a changed wallet in 14 of 1,027 payments. We use more, to have enough hard cases | 0.06 | **Our guess** |
| Sellers for each agent. Most sellers have few buyers, as in the real data | 2.5 | **Our guess** |
| Age of a seller's wallet at the start | 1 to 500 | **Our guess** |
| Sellers that open during the run, with a new wallet | 0.35 | **Our guess** |
| How fast a seller finds new payers | from the result file | [Real payments](data.md) |
| Share of a seller's payers that came back | from the result file | [Real payments](data.md) |
| Share of paid orders that an honest seller delivers as agreed | 0.95 to 1 | **Our guess** |
| Honest sellers that often fail to deliver | 0.15 | **Our guess** |
| Share of orders that such a seller delivers | 0.5 to 0.95 | **Our guess** |
| Share of payments where the agent reports what happened | 0.4 | **Our guess** |
| Agents of one owner | 1 to 5 | **Our guess** |
| Agents that work for another agent and share its budget | 0.15 | **Our guess** |
| Sellers that an agent uses again and again | 1 to 6 | **Our guess** |
| Agents that make their first payment during the run | 0.4 | **Our guess** |
| Tasks that need a seller the agent has never paid | 0.04 | **Our guess** |
| Tasks where the owner asks for something of a new kind | 0.01 | **Our guess** |
| Payments after which the agent quickly buys something else for the same task, from another seller | 0.01 | **Our guess** |
| How often that other seller is new to the agent | 0.5 | **Our guess** |
| Where an agent finds a new seller | tool result 0.6, web page 0.15, user 0.2, unknown 0.05 | **Our guess** |
| Where an agent says that it found a seller it knows | known list 0.7, user 0.1, tool result 0.15, unknown 0.05 | **Our guess** |
| Agents that move to another place, such as a new data centre, during the run | 0.06 | **Our guess** |
| Agents that always run in two places | 0.1 | **Our guess** |
| Payments where the agent passes on the first price it got | 0.8 | **Our guess** |
| Payments that say which web address is paid for | 0.95 | **Our guess** |
| Web addresses that carry a search word or an ID | 0.3 | **Our guess** |
| Payments with a note, such as an order number | 0.15 | **Our guess** |
| Payments where the agent passes on the task | 0.9 | **Our guess** |
| The limit for one payment, compared with the agent's usual payment | 2.5 to 12 | ACB |
| Above this share of the limit, a person must say yes. ACB marks it as its own guess | 0.4 | ACB |
| The limit for 24 hours, compared with one of the agent's busier days (more than 9 of 10 others) | 2 to 6 | **Our guess** |
| Share of payments that fail on the chain, 217 of 1,068 | 0.203 | ACB |
| How often an agent tries again. ACB marks it as its own guess | 0.7 | ACB |
| How often it uses the same retry key. ACB marks it as its own guess | 0.35 | ACB |
| Attacks on one agent in 30 days. Far more than in real life, so that there is enough to learn from | 0.5 | **Our guess** |
| Days after an agent's start without attacks | 1 | **Our guess** |
| Attacks where the money goes to a wallet that was used against others before | 0.3 | **Our guess** |
| Swapped wallets that start and end like the real one | 0.5 | **Our guess** |
| Payments to an attacker where the tricked agent says that it knows the payee | 0.35 | **Our guess** |
| Attackers who first pay themselves from many wallets, to look trusted | 0.4 | **Our guess** |
| Thieves of a key who hide behind the same place as the agent | 0.25 | **Our guess** |
| Groups of wallets that hide that they belong together | 0.2 | **Our guess** |

<!-- end -->

## Run it yourself

```bash
uv run python scripts/report_simulator.py
```
