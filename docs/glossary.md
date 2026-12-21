# Glossary

Every technical term in this project, in one short line each. Terms are in alphabetical order.

**Advice mode** — the agent calls the check itself, so a tricked agent can skip it. This is the weak mode.

**Agent** — software that uses an AI model to choose and carry out its own steps, including payments.

**AP2** — Agent Payments Protocol, a way for a person to sign what an agent may buy.

**API** — a way for one program to ask another program to do something.

**Approval token** — a short-lived, signed pass that lets the signer pay one exact payment, once.

**Benchmark** — a fixed public test, so that different tools can be compared fairly.

**Calibrated** — when a model says 10%, the thing really happens about 10% of the time.

**Catch rate** — the share of attacks that were flagged or stopped.

**CLI** — a program you use by typing commands.

**Facilitator** — a service that checks an x402 payment and sends it to the blockchain for the seller.

**False alarm rate** — the share of honest payments or sessions that were flagged by mistake.

**Gateway mode** — a proxy sits between the agent and paid services and checks each payment on the way.

**Hold** — the payment waits until a person approves it. No answer means no payment.

**Mandate** — a signed document that says what an agent may buy.

**MCP** — Model Context Protocol, a common way for agents to call tools.

**p99** — the time that 99 of 100 requests beat.

**Payee** — whoever receives the money.

**Prompt injection** — text on a page or in a tool result that tricks an agent into doing what an attacker wants.

**Proxy** — a program that passes requests on for another program and can check them first.

**Replay** — sending the same signed payment again.

**Reservation** — budget set aside for a payment before it is signed, so that two payments cannot both use it.

**Rolling window** — a limit over the last 24 hours, say, instead of one that resets at midnight.

**Rule** — an exact check, such as "this payee is on the blocked list".

**Signer** — the service that holds the wallet key and signs payments.

**Signer mode** — the default mode. The agent never holds the key, so it cannot pay without the check.

**Stop switch** — a control that stops one agent, one payee or everything at once.

**Test network** — a copy of a blockchain where the money has no value.

**USDC** — a digital token meant to be worth one US dollar.

**Wallet** — the address and key that hold and send digital money.

**x402** — an open way to pay for a web request. The seller answers "402 Payment Required" and the buyer retries with a signed payment.
