# Tillkeeper signer

A separate service that holds the wallet key. It will sign a payment only when it gets a valid approval token for that exact payment.

It has its own small codebase so that it is easy to read and hard to break. It must never import the main `tillkeeper` package. A test checks this.

Status: not built yet. It comes in milestone 2.
