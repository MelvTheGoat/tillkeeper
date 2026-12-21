# Tillkeeper signer

A separate service that holds the wallet key. It signs a payment only when it gets a valid approval token for that exact payment.

It has its own small codebase so that it is easy to read and hard to break. It must never import the main `tillkeeper` package. A test checks this.

It works on test networks only and refuses to start with any other.

| Call | Who | What it does |
|---|---|---|
| `POST /sign` | Anyone with a valid token | Signs the approved payment, once |
| `POST /tokens/{id}` | Only the core service | Says what a token was used for. An unused token is cancelled. |
| `GET /health` | Anyone | Says that it runs, and gives the wallet's public address |

[How it signs, and why](../docs/decisions/0008-how-the-signer-signs.md).
