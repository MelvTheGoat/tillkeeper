# Demo

A demo shop, a facilitator and a local test chain, for made-up money only. `make demo` in the main folder starts them and runs a scripted buyer, [`scripts/buy.py`](../scripts/buy.py).

| File | What it is |
|---|---|
| `src/tillkeeper_demo/shop.py` | An honest seller that takes x402 payments |
| `src/tillkeeper_demo/facilitator.py` | Checks signed payments and puts them on the local chain |
| `src/tillkeeper_demo/chain.py` | Reads balances and hands out made-up money |
| `genesis.json` | The start of the local chain: a copy of the test USDC contract, made by `copy_usdc.py` |

[More about it](../docs/x402.md#try-it-on-a-chain-on-your-machine).
