# 0012: How we find x402 payments on the chain

Date: 21 December 2026

## Decision

We read every signed USDC payment on Base and Polygon, and count those that go to an address on a public list of x402 sellers.

## Why

- A signed payment leaves the same two lines in the USDC contract's log whoever sent it. Reading those lines needs no account and no paid data.
- The chain has no mark that says "x402". Other apps also use signed payments, and they move far more money. Without the lists, they would hide the purchases that we want to study.

## What we looked at and left out

- **Counting payments sent by known facilitators.** Some facilitators publish their addresses at `/supported`, but Coinbase asks for an account first. This would miss most payments. We use it only as a check.
- **Lists of addresses that others put together.** We found one, but it has not changed for over a year, and we would have to trust it without a source for each address.
- **Dune.** It needs an account, and anyone should be able to run our numbers again.

## Rules for this data

- The raw data stays on the machine that collected it. The repo holds totals and spreads.
- No spread covers fewer than ten wallets.
- We never try to find out who owns a wallet, and never call a real one a fraud.
