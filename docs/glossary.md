# Glossary

Every technical term in this project, in one short line each. Terms are in alphabetical order.

**Adapter** — a small program that turns one format into another.

**Advice mode** — the agent calls the check itself, so a tricked agent can skip it. This is the weak mode.

**Agent** — software that uses an AI model to choose and carry out its own steps, including payments.

**Alert** — a message that a number has left its normal range, so that somebody looks.

**Allowance** — a signed note that lets the signer pay a few known payees a little while Tillkeeper cannot be reached.

**AP2** — Agent Payments Protocol, a way for a person to sign what an agent may buy.

**API** — a way for one program to ask another program to do something.

**Approval token** — a short-lived, signed pass that lets the signer pay one exact payment, once.

**Asset** — the currency or token that a payment uses.

**Benchmark** — a fixed public test, so that different tools can be compared fairly.

**Blockchain** — a shared list of payments that many computers keep, and that nobody can change later. Each new part of the list is a block.

**Calibrated** — when a model says 10%, the thing really happens about 10% of the time.

**Card gateway** — our program that answers the card company when a shop charges an agent's card.

**Catch rate** — the share of attacks that were flagged or stopped.

**Checksum** — a few extra digits or letters that show if an address or a number was written wrongly.

**Claim** — something an agent says without proof. It can raise the risk score but never lower it.

**CLI** — a program you use by typing commands.

**Conformal test martingale** — a score that grows only if new values keep being higher than older ones by more than chance allows. We use it to find slow drains.

**Contract** — a program that runs on a blockchain. USDC is one: it keeps the list of who owns how much.

**Cookie** — a small note that a website leaves in your browser. Ours only says that you have logged in.

**CSV** — a simple text file with one row on each line and commas between the columns.

**Dashboard** — a page with charts that shows how a system is doing right now.

**Decision tree** — a list of yes-or-no questions that ends in a number.

**Drift** — a slow change in what payments look like, so that a model knows less and less about them.

**Dry run** — to ask what would happen, without doing it.

**Ed25519** — a common public-key method for signing data.

**EIP-3009** — a standard for a signed note that lets anyone move a set amount of a token to a set address, once, until a set time. x402 pays with these notes.

**ES256** — a common public-key method for signing data. AP2 uses it.

**Exit code** — the number that a command gives back when it ends. Scripts use it to see how it went.

**Expected cost** — what an answer costs on average: each thing that can go wrong, times how likely it is.

**Expected loss** — the chance of a loss times the amount.

**Facilitator** — a service that checks an x402 payment and sends it to the blockchain for the seller.

**False alarm rate** — the share of honest payments or sessions that were flagged by mistake.

**Feature** — one number that a model looks at, such as the time since the last payment.

**Forecast** — an estimate of what will be spent, with a range.

**Gate** — a test that a new model must pass before it may be used.

**Gateway mode** — a proxy sits between the agent and paid services and checks each payment on the way.

**Gradient-boosted trees** — many small decision trees, each trained to fix the mistakes of the ones before it.

**Grafana** — an open program that draws dashboards.

**Hash** — a short fingerprint of some data. You cannot get the data back from it.

**HMAC** — a hash that also needs a secret, so that only those who know the secret can make it.

**Hold** — the payment waits until a person approves it. No answer means no payment.

**Hook** — a place where a library lets you add your own step. x402 has one just before a payment is made.

**IBAN** — an international bank account number.

**ISO 20022** — a standard for messages between banks and their customers.

**JSON Schema** — a standard way to describe what a JSON message must look like.

**JWT** — the most common format for signed tokens on the web. Tillkeeper does not use it.

**Kafka** — a program that passes many messages between many systems. We do not use it.

**Label** — what we know about a payment afterwards: it was fine, or it was wrong.

**Load balancer** — a server in front that shares out requests among several others, and often ends HTTPS.

**Lock** — a way to make two pieces of work take turns, so that they cannot both change the same thing at once.

**Mandate** — a signed document that says what an agent may buy.

**Mapping file** — a small file that says which column of your data holds what.

**MCP** — Model Context Protocol, a common way for agents to call tools.

**Model** — a program that learned from examples how to give a score.

**Neural network** — a model made of many simple sums, loosely like nerve cells.

**Node** — a computer that keeps a copy of a blockchain and answers questions about it.

**Open model** — an AI model that anybody can download and run on their own machine.

**Outcome** — what became of a payment, such as a delivery, a refund or a complaint.

**p99** — the time that 99 of 100 requests beat.

**pain.001** — the ISO 20022 file with which a company asks its bank to pay many accounts.

**Parameters** — the numbers that an AI model has learned. More of them usually make it more able, and slower.

**Parquet** — a file format for large tables.

**Payee** — whoever receives the money.

**Playground** — the service that runs our demo agents for visitors of the website.

**Point-in-time recovery** — a kind of backup that can bring a database back to any minute.

**Policy** — the file where the owner writes what agents may spend.

**Prometheus** — an open program that collects numbers from other programs and works out alerts.

**Prompt injection** — text on a page or in a tool result that tricks an agent into doing what an attacker wants.

**Proxy** — a program that passes requests on for another program and can check them first.

**PSI** — population stability index, a measure of how much the spread of a number has changed. 0 means no change.

**Quote** — the price that an agent expects to pay, before the bill comes.

**Replay** — sending the same signed payment again.

**Reservation** — budget set aside for a payment before it is signed, so that two payments cannot both use it.

**Retry key** — an ID for one payment, so that sending it twice pays only once.

**Rollback** — going back to the version before.

**Rolling window** — a limit over the last 24 hours, say, instead of one that resets at midnight.

**Rule** — an exact check, such as "this payee is on the blocked list".

**Runbook** — a page that says what to do when an alert comes.

**Sanctions list** — a government's list of people and companies that nobody may do business with.

**Sandbox** — a made-up owner with an agent that shops with test money, so that a visitor can try everything.

**SD-JWT** — a signed list of facts in which some facts can be left out when it is shown.

**Secret manager** — a service that keeps keys and passwords, and gives each program only its own.

**Seed** — a number that starts a random process. The same seed always gives the same result.

**Settle** — to find out what became of an allowed payment, then count it as spent or give its money back to the budget.

**Signer** — the service that holds the wallet key and signs payments.

**Signer mode** — the default mode. The agent never holds the key, so it cannot pay without the check.

**Silent run** — a new model judges real payments next to the live one, but its answers change nothing.

**Simulator** — a program that makes up realistic data. Ours makes up agents, sellers, payments and attacks.

**Slow drain** — a theft in many small amounts over days, each too small to notice.

**SQLite** — a small database in one file.

**Standard input and output** — the plain way for one program to send text to another on the same machine.

**Stop switch** — a control that stops one agent, one payee or everything at once.

**Terraform** — a program that creates servers and other cloud parts from files, so that everybody can read what is there.

**Test network** — a copy of a blockchain where the money has no value.

**Threat model** — a list of who could attack a system, how, and what stops them.

**Token (AI)** — a piece of a word. AI models read and write tokens, and are paid by the token.

**TOML** — a simple text format for settings.

**Trust score** — a number from 0 to 100 that sums up what speaks for a payee.

**USDC** — a digital token meant to be worth one US dollar.

**Virtual card** — a card number without a plastic card.

**Wallet** — the address and key that hold and send digital money.

**Webhook** — a message that a service sends to a web address of yours when something happens.

**Worker** — a program that runs in the background and does regular jobs, such as settling payments.

**x402** — an open way to pay for a web request. The seller answers "402 Payment Required" and the buyer retries with a signed payment.
