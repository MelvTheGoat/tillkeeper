# 0017: Why trees, and how we train them

Date: 22 December 2026

## Trees, not a neural network

[Our test](../models.md#a-network-that-remembers-did-not-help-enough) showed no clear gain from a network. Trees are small, need no extra library in the service, and can say which number raised the risk.

`scripts/try_sequence_model.py` repeats the test. It needs one more library, JAX, and gets it in an environment of its own. The project does not depend on it.

## Every payment is learned in four versions

With everything known, without claims, without outside facts, and without both. "Outside facts" are the public blockchain and what other owners do. So one model works in an installation that knows a lot and in one that knows little. For half of the payees we hide the blockchain in all versions.

## What may never lower the risk

For 27 of the 45 numbers, more may only ever raise the risk, or only ever lower it. For example, a price further above the quote can never look safer. Training enforces this, and a test checks the finished model.

## Limits count honest working days

A held payment costs a person's time and stops the agent's work. So the budget is the share of an honest agent's working days with a held payment: 2%, and 0.2% for a block. The decision engine in milestone 10 will weigh costs instead.

## Things we got wrong first

- **Our first results were too good.** Simulated honest agents never bought from a second seller in the middle of a task, but attackers did. We added such honest purchases, and fewer attacks were caught.
- **Honest prices always matched the quote.** The model then called every small difference an attack, and did badly on ACB. Now one seller in ten charges by use.
