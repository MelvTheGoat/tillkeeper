# 0007: One lock per owner, in Postgres

Date: 21 December 2026

## Decision

Every check takes a lock on its owner's row in Postgres. Checks for one owner run one after another. Checks for different owners run side by side. Redis only counts requests for the rate limits.

## Why

- Two payments at the same moment must not both fit into the last of the budget. A lock is the simplest way to be sure, and easy to test: 40 payments at once, and only the ones that fit pass.
- The budget, the decision and the log entry are saved together or not at all.
- If Redis is lost, no budget is lost. Checks go on without rate limits. Logins stop, so that nobody can guess passwords freely.

## Cost

One owner cannot have many checks at the same time. If a large owner needs more, we can lock a smaller part, such as one group of agents, for limits that apply only there.
