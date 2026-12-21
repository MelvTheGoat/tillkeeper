# 0009: Test payments on a copy of the real contract

Date: 21 December 2026

## Decision

`make demo` and the tests on every push use a blockchain that runs on the same machine. It starts from `demo/genesis.json`, a copy of the test USDC contract from the Base Sepolia test network. `demo/copy_usdc.py` makes that file.

## Why

- Payments are checked by the same contract code as on the test network. A simple stand-in contract could accept something that the real one refuses.
- It works without an account, without test money and without the internet. Anyone can run it.
- We can hand out made-up money, so tests can start from a known balance.

We also have `make testnet`, which uses the real test network. It needs free test USDC from a website, so it cannot run on every push.

## What we learned from it

The copy found two mistakes that simple tests had missed. The signer wrote addresses in lower case, which some x402 services refuse. And two equal orders at the same moment counted as one payment.

It also showed a risk. When the local chain is started again from the beginning, the old payments are gone from it, and the worker gives their money back to the budget. A node of the wrong network would cause the same. So the worker now asks each node for its chain ID first ([decision 0006](0006-when-budget-is-freed.md)).

## Cost

The copy can get old. If the contract on the test network changes, run `demo/copy_usdc.py` again.

Results from this chain are labelled "local test chain". We never mix them with results from the test network.
