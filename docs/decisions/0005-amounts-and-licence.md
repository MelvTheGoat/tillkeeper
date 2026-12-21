# 0005: How we write amounts, and which licence we use

Date: 21 December 2026

## Amounts are whole numbers in the smallest unit

x402 and most card systems already work this way. Whole numbers are exact, and there is one way to write each amount.

An agent may confuse the units. Both mistakes are safe:

- It sends `"0.01"` instead of `"10000"`. The request is refused with a message that explains the unit.
- It sends `"5"` and means five dollars. It gets a token for five millionths of a dollar, and the signer refuses to sign five dollars with it.

The number of decimals comes from our own table. If a request could set it, a false number would make a large payment look tiny.

## The licence is Apache 2.0

x402 and Agentic Commerce Bench use the same licence. It lets companies use and change the code, and it includes a patent grant.
