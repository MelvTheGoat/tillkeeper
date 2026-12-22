# 0015: How we run benchmarks, and when a payment is a repeat

Date: 22 December 2026

## Benchmarks run the live code

The service's rules read a database. A benchmark has hundreds of thousands of payments, and a database would take hours. So `src/tillkeeper/replay.py` keeps the same facts in memory and calls **the same rules**.

Two pieces of code that collect facts can drift apart. A test sends the same random payments to both and fails if one answer differs.

For ACB we follow the paper's method: limits come from honest training sessions only, and the test half is used once, for the score. ACB's code and data are downloaded and never copied into this repo.

## A failed payment is a repeat only if the money left

A seller can take the money and say that the payment failed. The agent then pays again.

- **We first tried to block every second payment** while the first one could still go through. In the simulator this held far too many honest payments, because honest payments fail too.
- **Now the agent's report starts a check.** When it reports a failed payment, the service asks the signer and the blockchain at once. If the money really left, the same payment is blocked for 10 minutes. The same payment means the same agent, payee, web address, amount, asset and network.

**What this misses.** A seller can wait before it sends the first payment to the chain. Then nothing has left yet when we look, and a second payment is allowed. The budget still counts both, and the background worker finds the first one later. An agent that never reports a failure gets no help from this rule.

## One approval limit per agent

An owner can set `approval_above` for one agent. The lowest of the owner's, the agent's and its parents' limits counts. A single limit for all agents fitted neither ACB nor the simulator, because agents pay very different amounts.
