# 0014: How the simulator works

Date: 22 December 2026

## Decision

We wrote our own simulator. An agent first lives an honest life of 60 days. An attack then changes a few of those payments, or adds some that look like them.

## Why

- **No public data.** Nobody publishes real agent payments with fraud marked in them. We looked for some, and found only other simulated sets.
- **An attack that starts from honest payments gives less away.** If honest and attack payments came from two different pieces of code, a model could learn the difference between the two pieces of code.
- **Attacks need a past and a future.** A slow drain or a creeping price can only be seen across many payments. A table with one row per attack cannot show them.

## Choices that matter

- **Prices and times come from real x402 payments,** and category prices, failures and retries come from ACB's published settings. All else is our guess, and the page says so for each number.
- **An attacker knows something about the owner's limits,** so attacks stay below them. An attack above a limit is easy, and a limit already stops it.
- **We count what was really lost.** For an overcharge that is the difference, not the whole payment.
- **Attacks are rare for one agent** (one in two months), but far more common than we would expect in real life. A model's score must be corrected for this before anyone reads it as a real chance.

## What this cannot tell us

Whether real attackers behave like this. We use the simulator for training and for comparing versions. Our main outside test is a benchmark that others made.
