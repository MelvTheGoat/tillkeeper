# 0015: When a payment is a repeat

Date: 22 December 2026

## A failed payment is a repeat only if the money left

A seller can take the money and say that the payment failed. The agent then pays again.

- **We first tried to block every second payment** while the first one could still go through. In the simulator this held far too many honest payments, because honest payments fail too.
- **Now the agent's report starts a check.** When it reports a failed payment, the service asks the signer and the blockchain at once. If the money really left, the same payment is blocked for 10 minutes. The same payment means the same agent, payee, web address, amount, asset and network.

**What this misses.** A seller can wait before it sends the first payment to the chain. Then nothing has left yet when we look, and a second payment is allowed. The budget still counts both, and the background worker finds the first one later. An agent that never reports a failure gets no help from this rule.
