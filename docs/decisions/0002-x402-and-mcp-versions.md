# 0002: Which x402 and MCP packages to install

Date: 21 December 2026

## Decision

Use `x402[evm,fastapi,httpx]>=2.31` together with `mcp>=2.4`. Never use the `x402[mcp]` extra. We write the small part that carries x402 payments over MCP ourselves, from the x402 spec.

## Why

The `x402[mcp]` extra in version 2.31 needs `mcp` below version 2. If you ask for that extra and a new `mcp`, the installer gives no error. It goes back to `x402` 2.25.0.

We ran the installer both ways on 21 December 2026:

| Asked for | Got |
|---|---|
| `x402[mcp]` and `mcp>=2.4` | `x402` 2.25.0 and `mcp` 2.4.0 |
| `x402[evm,fastapi,httpx]>=2.31` and `mcp>=2.4` | `x402` 2.31.0 and `mcp` 2.4.0 |

An old version matters here. x402 had critical security holes that were fixed in August 2026, and most scanners do not warn about them. See [the facts page](../sources.md#known-weak-spots).

## Cost

We must keep our x402-over-MCP code in step with the spec. We can drop it when the extra supports `mcp` 2.
