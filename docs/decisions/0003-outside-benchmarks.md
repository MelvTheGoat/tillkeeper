# 0003: How we use the outside benchmarks

Date: 21 December 2026

## Decision

- Scripts download Agentic Commerce Bench (ACB) and AgentDojo at a fixed version into `data/`, which git ignores. We never copy them into this repo.
- AgentDojo runs in its own throwaway environment, never in our lock file.
- We compare our ACB results with two averages from the paper, not one:
  - 0.32 for its rules alone.
  - 0.41 for its rules plus its check of the agent's text. This is the one to beat.

## Why

- A fixed version means anyone can get the same numbers.
- AgentDojo installs packages for many AI model vendors. We do not need them.
- The paper's Table 3 has a column for rules alone and a column for the full system. Comparing only with the lower one would make us look better than we are.

Both averages are our own sums over the 20 attack types in Table 3. The paper does not print them.
