# 0001: One repo, with the signer as its own package

Date: 21 December 2026

## Decision

Everything lives in one repo. The Python parts form one uv workspace (a set of packages that share one lock file).

- `src/tillkeeper` is the main package: the check, API, command line tool and MCP server.
- `signer/` is a separate package with its own dependencies. It never imports the main package. A test fails if it does.

## Why

- One repo means one test run covers a change that touches several parts.
- The signer holds the wallet key. Fewer lines and fewer packages mean fewer ways to break it.
- A separate package can be built into its own image and run with its own key and its own access rights.

## Cost

The signer needs its own copy of the code that reads an approval token. We will test both copies against the same set of examples.
