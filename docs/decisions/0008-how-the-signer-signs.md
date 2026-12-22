# 0008: How the signer signs

Date: 21 December 2026

## Decision

- The signer writes a token down as used before it signs. If it crashes in between, the payment is lost, but it can never be signed twice.
- It signs what the token says, not what the caller sent. It compares the two first and refuses any difference.
- It knows the name and version of each token contract itself. Sellers send these too, and it ignores theirs.
- It picks the one-time number and the end time of each payment. A payment is valid for at most 5 minutes.
- It refuses to start with any network that is not a test network.
- It pays only for the owners that its settings name. (Added on 22 December 2026.)
- It keeps its records in SQLite, a small database in one file, on its own disk.

## Why

The signer is the one part that must not fail. It has few packages, no access to the main database and about 300 lines of code. If the main service is broken into, the attacker can still not reach the wallet key, but could make approval tokens. The wallet should therefore hold only what you can afford to lose.

## Cost

There can be only one signer for each wallet, because the list of used tokens is in one file. If it is down, nothing gets paid. That is the safe way to fail.
