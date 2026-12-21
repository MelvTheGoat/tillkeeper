# 0011: The MCP server and the command line tool sit on top of the API

Date: 21 December 2026

## Decision

Both use the API with the agent's own key. They have no other way in. Over HTTP, the MCP server runs inside the API program at `/mcp` and sends each tool call through the API.

## Why

- There is one place that checks keys, limits and requests. A tool cannot do more than the agent's key allows.
- The formats of the tools are made from the same code as the API. They cannot drift apart.

## Choices inside it

- **We use the lower-level server class of the `mcp` package.** The easier class, `MCPServer`, builds each tool from a Python function, checks the input itself and explains mistakes in its own words. We want one check, in the API, and one form for every error, with a fixed code and a next step.
- **Four tools for now.** `forecast_spend` and `look_up_payee` come when there is a forecast and payee data. A tool that only says "not ready" would waste an agent's time.
- **A dry run is a real check.** It runs the same rules on the same budget, but it records nothing and gives no token. Its decision ID is always `dry_run`.
- **Paid MCP tools are paid by the gateway.** Agents need no new code. The `x402` package has no part for this that works with `mcp` version 2 ([decision 0002](0002-x402-and-mcp-versions.md)), so we wrote it from the x402 rules.
- **We check a tool's real address.** A seller can claim any name for its tool. The check and the signature use the address that the gateway called, and the name of the tool that the agent called.

## Cost

A check over MCP makes two calls to the API: one to see whose key it is and one for the check. Both count for the rate limit.
