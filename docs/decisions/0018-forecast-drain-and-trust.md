# 0018: Simple methods for the forecast, slow drains and trust

Date: 22 December 2026

## The forecast repeats past days

We make possible futures from the agent's own past days. It is less than 200 lines of plain Python, and one forecast takes some hundredths of a second.

- **Why no trained model?** There is no public data that shows how paying agents spend. A model trained on our simulator would only learn our guesses. Past days need no such guess.
- **Borrowing.** Agents differ a lot in how much they spend, so the amount of another agent says little. A first version borrowed amounts too and made the forecast worse. Now a new agent borrows only the rhythm.
- **The range was too narrow at first**, because habits change. We added a slow drift, and more doubt for new agents. We set both on simulated worlds that the [results](../forecast.md) do not use.

## The slow-drain test compares days, not payments

- The owner sets the rate of false warnings directly. Most other methods need a limit that nobody can explain.
- It needs no idea of what a normal amount is. It only asks if a day is high compared with earlier days of the same agent.
- The newest 14 days are left out of the comparison, so that a slow rise does not hide itself.
- **It only warns.** Honest growth looks the same as theft, so stopping payments would punish busy agents.

## Trust comes from money, not from numbers of buyers

A buyer counts only if it spent money at other sellers too. Our first idea was "other sellers with at least 10 buyers". Ten fake wallets would have been enough to fake such a seller. Now the other seller must be one of 50 with many careful buyers. [What is left to cheat](../forecast.md#how-much-a-payee-can-be-trusted) is on the page.

Our data shows only x402 payments, so we cannot see if two payees got their first money from the same wallet. The risk model can use that link, but the score does not have it yet.

The score does not change a decision. The risk model learned from other facts about payees, and we have no real data to test a new one. It helps an agent to choose between sellers.

## The facts come from a file

The service does not read the blockchain by itself. A script turns public payments into a file, and a person loads it. So the payment service needs no connection to a blockchain node, and nobody can slow it down from there.
