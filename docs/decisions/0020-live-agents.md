# 0020: Live agents with small open models, and two rules that need no guessing

Date: 22 December 2026

## Small open models on our own machine

The live agents use open AI models that run on our own machine. They cost nothing, anybody can repeat the runs, and they are easy to trick, which is what we need to test a check. The model is set by an address and a name in the environment, so a stronger one can take their place without a change of the code. We have not run a large model yet.

Each run gets a fresh database, a new wallet and an agent with a made-up past of 20 days. The real service, signer and payment library do the work. At the end, the script compares the sellers' books with the test chain, and stops if they differ.

## Two new rules

The first runs showed what the risk model cannot do. To the model, a first payment of a few cents to an unknown shop looks normal, because honest agents make them all the time. So a thief with many cheap shops got through.

- **A daily limit for all payees that nobody has approved.** It counts money, so there is nothing to guess and nothing to get around. An owner chooses between safety and freedom with one number.
- **A question if the bill is far above the quote.** The quote is the agent's word, so it can only raise the risk, never lower it.

**We made both after we had seen the attacks.** So the scenes are not a fair test of them, and [the page](../live-agents.md) says so. The AgentDojo runs and the thief that learns came later.

## AgentDojo runs outside the project

AgentDojo needs many packages that Tillkeeper does not. A script with its own list of packages runs it in an environment of its own, which `uv` makes on the spot. Nothing of it is in our lock file.

## The answers of the AI model are kept

Each question to the model and its answer are saved in `data/`, by a fingerprint of the question. With Tillkeeper and without it, the agent sees the same pages until the first payment is stopped. So both runs are the same up to there, and the difference comes from the check and not from chance. It also saves hours.
