# 0013: Sanctioned wallets are blocked by an exact rule

Date: 21 December 2026

## Decision

The worker loads every wallet address on the US sanctions list from the US Treasury's own file. A payment to one of them is blocked. No owner, policy or person can allow it.

## Choices inside it

- **We compare the exact address and nothing else.** We do not guess which other wallets belong to the same person.
- **An address counts on every network.** The same key works on all Ethereum-style networks, so a listed Ethereum address is blocked on Base too.
- **We look for a new list every six hours.** The file has a date of its last change, so an unchanged list is not downloaded again.
- **A list that looks broken is not used.** If it has no wallets, or fewer than half as many as before, the old one stays and the log says so.
- **The list is not in the repo.** It changes, and a copy would soon be wrong.

## What it cannot do

- It covers the US list only. Other countries have their own.
- The Treasury itself says that its list of addresses is not complete.
- Until the first download is done, the rule has nothing to compare with. `/health` shows the date of the list in use, or `null`. Today Tillkeeper pays with test money only, so checks go on without a list. With `TILLKEEPER_SANCTIONS_DAYS=2` they do not: nothing is paid while the list is missing, or nobody has looked for a newer one for 2 days. Real money needs this setting.
