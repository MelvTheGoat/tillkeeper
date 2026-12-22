# What Tillkeeper costs

The program is free. You pay for the machines it runs on, and for the time of the people who answer its questions. **That time costs far more than the machines.**

## Machines

We do not run Tillkeeper in the cloud yet. So this is worked out from [our load test](service.md#how-fast-it-is) and from list prices, not from a real bill. For 1,000 checks:

<!-- table: cost-checks -->

| Checks each second, all day | Checks in a month | One machine | 4 machines, so that one can break |
| --- | ---: | ---: | ---: |
| 0.1 | 262,800 | $0.50 | $1.99 |
| 2 | 5,256,000 | $0.033 | $0.11 |
| 20 | 52,560,000 | $0.01 | $0.018 |
| 100 (the most within our goal) | 262,800,000 | $0.0084 | $0.0099 |

<!-- end -->

The faster it runs, the less one check costs, because a machine costs the same when it waits. About 2 a second is what one study counted for all x402 payments on two large networks together ([source](sources.md#real-payments)). Most installations will have far fewer, so **count on the price of the machines, not on the price of a check.**

The disk is part of the prices above, and hardly matters:

<!-- table: cost-disk -->

| What | How much |
| --- | ---: |
| Disk for one check | 8.2 KB |
| Disk for 1,000 checks, kept for 12 months | $0.0079 |

<!-- end -->

| What we assume | Source |
|---|---|
| $0.1785 for an hour of a machine with 4 cores: c7i.xlarge in the region us-east-1 of AWS, on demand | [Vantage](https://instances.vantage.sh/aws/ec2/c7i.xlarge), 22 December 2026 |
| $0.08 for a month of 1 GB on disk: gp3 storage of AWS | [AWS](https://aws.amazon.com/ebs/general-purpose/), 22 December 2026 |
| Answers and events are kept for 12 months | Our guess |
| 4 machines are enough for the service to go on when one breaks: 2 for the API and 2 for the database | Our guess |

Not in it: a load balancer, backups, traffic, and the people who look after it.

To see your own number on [the dashboard](runbook.md), say what all your machines cost in an hour with `TILLKEEPER_USD_PER_HOUR`.

## People

Limits and rules stop some honest payments, and somebody has to answer or finish the task. [This table](holds.md#what-it-saves-and-what-it-costs) shows how many minutes that took in our simulator, next to what Tillkeeper saves. For payments of a few cents, the time costs more than the attacks would take.

These settings lower it:

- a higher `[approval] above`, so that fewer payments need a yes,
- `[payees] allowed`, for sellers that you know,
- a higher `[costs] person_minute`, if an hour of your people costs more than we think.

## The AI model

Tillkeeper needs none for its decisions. Only the demo agents on [the website](website.md) use one. `PLAYGROUND_TOKENS_A_DAY` limits what they use.
