# Real payment data

We found no public set of real agent payments with a label that says which ones were fraud. So we use real payments only for what they can show: prices, timing and the history of sellers.

**These numbers do not show how AI agents behave.** The chain shows that a wallet signed a payment. It does not show if a person, a script or an AI agent was behind it. [TRM Labs](https://www.trmlabs.com/trm-tech-blog/whos-actually-paying-measuring-ai-agent-payments-onchain) screened x402 payments and judged that only a small part looks agent-made.

## What we read

- **Signed USDC payments on Base and Polygon.** The payer signs, and someone else sends the payment to the chain. x402 pays this way, but so do other apps. We read every one of them for 30 days, from public nodes that need no account.
- **Two public lists of x402 sellers,** from Coinbase and PayAI. We keep the payment address and the listed prices. We drop the seller's web address, because we do not need to know who owns a wallet.

We count a payment as x402 if it goes to an address on one of the lists. This misses sellers that are on neither list. It also counts other payments to the same address, such as money that the seller moves around.

This page shows totals and spreads only. Anything that covers fewer than ten sellers is hidden, because it could point at one of them.

## Before and after cleaning

Some payments say nothing about buying. A wallet can pay itself, and a seller can pay its own shop from a second wallet to look busy. We take these steps in order.

Base:

<!-- table: base-steps -->

| Step | Payments | USDC | Middle payment, USDC | Payers | Sellers |
| --- | ---: | ---: | ---: | ---: | ---: |
| All signed USDC payments | 8,732,130 | 111,729,514 | 0.0185 | 116,724 | 47,209 |
| Paid to a listed x402 seller | 7,404,334 | 804,133 | 0.0185 | 37,157 | 3,063 |
| No payments to oneself | 7,402,259 | 804,060 | 0.0185 | 37,113 | 3,055 |
| Sellers with at least 10 buyers | 7,109,857 | 799,046 | 0.0185 | 36,171 | 748 |
| Sellers not fed by one or two payers | 6,828,377 | 791,316 | 0.0185 | 35,927 | 634 |

<!-- end -->

Polygon:

<!-- table: polygon-steps -->

| Step | Payments | USDC | Middle payment, USDC | Payers | Sellers |
| --- | ---: | ---: | ---: | ---: | ---: |
| All signed USDC payments | 5,890,686 | 102,662,207 | 0.01 | 78,504 | 16,629 |
| Paid to a listed x402 seller | 4,079 | 491,078 | 32 | 3,338 | 66 |
| No payments to oneself | 4,060 | 491,077 | 32.3 | 3,335 | 63 |
| Sellers with at least 10 buyers | hidden | hidden | hidden | hidden | fewer than 10 |
| Sellers not fed by one or two payers | hidden | hidden | hidden | hidden | fewer than 10 |

<!-- end -->

On Polygon nearly all signed payments go to addresses on neither list. Fewer than ten sellers are left after cleaning, so everything below is about Base.

The plan asks us to leave out sellers "fed by one or two payers" but gives no number. We chose 90% of the money, and that is our own choice. Other choices would give this:

<!-- table: fed-choices -->

| Two largest payers bring at least | Payments left | USDC left | Sellers left |
| --- | ---: | ---: | ---: |
| 50% | 6,451,637 | 780,198 | 202 |
| 75% | 6,712,443 | 788,836 | 486 |
| 90% | 6,828,377 | 791,316 | 634 |
| 95% | 6,856,053 | 792,688 | 681 |

<!-- end -->

## Prices, timing and history

"Middle" means that half of the values are lower and half are higher. The other columns work the same way: 5% of the values are below the first number.

<!-- table: payment-spreads -->

| Base, after cleaning | 5% | 25% | Middle | 75% | 95% |
| --- | ---: | ---: | ---: | ---: | ---: |
| Payments per day, all sellers | 146,326 | 164,476 | 231,101 | 273,377 | 318,848 |
| USDC per day, all sellers | 18,646 | 22,740 | 24,845 | 28,955 | 39,581 |
| Price of one payment, USDC | 0.001 | 0.005 | 0.0185 | 0.0195 | 0.02 |
| Payments per seller | 19 | 39 | 82 | 278 | 3,808 |
| Payers per seller | 10 | 12 | 15 | 23 | 82.7 |
| Payers who came back | 23.4% | 40.0% | 50.0% | 61.1% | 78.6% |
| Days with a payment, per seller | 9 | 14 | 20 | 26 | 30 |
| Different prices per seller | 1 | 2 | 4 | 7 | 17.7 |
| Payments at the seller's most common price | 30.0% | 52.7% | 72.7% | 94.7% | 100.0% |
| Payments per payer on a day with any | 1 | 1 | 1 | 34 | 260 |
| Sellers per payer on a day with any | 1 | 1 | 1 | 1 | 2 |
| USDC per payer on a day with any | 0.003 | 0.026 | 0.05 | 0.651 | 29.8 |
| Seconds between two payments of one payer to one seller | 0 | 1 | 5 | 62 | 3,605 |

<!-- end -->

Days differ a lot, as the first two rows show. The ten busiest sellers make up more than nine in ten of these payments. So a number per payment mostly describes those ten, and a number per seller describes a normal seller.

The history covers 30 days. A seller that looks new here can be much older.

## How we checked it

<!-- table: payment-checks -->

| Check | Base | Polygon |
| --- | ---: | ---: |
| Payments compared with a second company's node, all the same | 1,589 | 9,506 |
| Sellers left where at least 90% of payments are exactly a listed price | 561 of 634 | none |
| Paid to a listed seller, sent by an address that a facilitator publishes | 2.2% (1.2% to 4.2%) | 3.2% (1.9% to 5.5%) |
| Paid to someone else, sent by an address that a facilitator publishes | 6.0% (4.1% to 8.8%) | 21.2% (17.5% to 25.5%) |

<!-- end -->

The ranges in brackets are 95% ranges for a random sample.

The check of senders is weak. We found published addresses for only some facilitators, and Coinbase shows its list only to people with an account, so most senders stay unknown. The check of prices is stronger: a payment that is exactly a price on the seller's list is very likely a purchase.

## Run it yourself

```bash
uv run python scripts/collect_payments.py --days 1
```

```bash
uv run python scripts/check_payments.py
```

```bash
uv run python scripts/report_payments.py
```

The first command takes about a minute for each day and saves each day, so you can stop it and start it again. The lists of sellers change all the time, so a later run gives slightly different numbers. The raw payments stay in `data`, which git ignores.
