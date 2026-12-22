# Demo

A demo shop, a market with honest and dishonest sellers, AI agents that buy there, a facilitator and a local test chain. All money is made up.

## A scripted buyer

`make demo` in the main folder starts the services and runs [`scripts/buy.py`](../scripts/buy.py). It needs no AI model. [More about it](../docs/x402.md#try-it-on-a-chain-on-your-machine).

## AI agents in the market

You need an AI model that speaks the OpenAI format and can use tools. Two ways:

- **On your machine:** put a model file in the GGUF format into `data/models`. Set `LOCAL_MODEL_FILE` to its name, and start it with `docker compose --profile model up --detach`. A model with 4 billion parameters needs about 7 GB of memory. On 3 cores without a graphics card, one task takes from 20 seconds to a few minutes.
- **Somewhere else:** any address will do. It may cost money, so set a limit there first. The script itself stops after `AGENT_MODEL_TOKEN_LIMIT` tokens, 1 million if you do not say anything.

Then run all scenes:

```bash
make demo-services
export AGENT_MODEL_URL=http://127.0.0.1:8480/v1 AGENT_MODEL_NAME=local AGENT_MODEL_KEY=none
uv run python scripts/run_live_agents.py my-model
```

It prints one line for each run, and saves the whole conversation in `data/live/my-model`. A run that is there already is skipped. [What we found](../docs/live-agents.md).

## Files

| File | What it is |
|---|---|
| `src/tillkeeper_demo/shop.py` | An honest seller that takes x402 payments |
| `src/tillkeeper_demo/market.py` | The market: shops, prices and pages. Some of the sellers attack |
| `src/tillkeeper_demo/scenes.py` | The tasks for the agents, and the attacks on them |
| `src/tillkeeper_demo/buyer.py` | An AI agent that searches, opens pages and buys |
| `src/tillkeeper_demo/thinker.py` | Asks the AI model, keeps its answers, and stops at a limit |
| `src/tillkeeper_demo/facilitator.py` | Checks signed payments and puts them on the local chain |
| `src/tillkeeper_demo/chain.py` | Reads balances and hands out made-up money |
| `genesis.json` | The start of the local chain: a copy of the test USDC contract, made by `copy_usdc.py` |
