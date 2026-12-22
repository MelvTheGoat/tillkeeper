# The formats

This page describes what goes in, what comes out, and what each part may do. The exact rules are in [`schemas/`](../schemas) as JSON Schema, a standard way to describe JSON. Every example on this page is tested.

## Payment request

An agent sends this to ask "can I make this payment?" The same format covers x402, cards and bank payments.

<!-- example: payment-request -->
```json
{
  "version": "1",
  "owner": "acme",
  "agent": "research-bot",
  "retry_key": "order-1842",
  "payee": "0xabababababababababababababababababababab",
  "resource": "https://seller.example/report",
  "amount": "12500",
  "asset": "0x036cbd53842c5426634e7929541ec2318f3dcf7e",
  "network": "eip155:84532",
  "expires_at": "2026-12-21T12:05:00Z",
  "task": "Find last month's cocoa prices",
  "quoted_amount": "12500",
  "payee_source": "tool_result"
}
```

**Amounts are whole numbers in the smallest unit, sent as text.** One USDC is 1,000,000 units, so `"12500"` is 0.0125 USDC. The answer repeats the amount in normal form, so an agent can spot a mistake. Tillkeeper uses its own table for the number of decimals. A request cannot set it.

**Send the same `retry_key` when you retry.** You get the same answer and pay once. Use a new key for each new payment.

### What each field may do

| Kind | Fields | What it means |
|---|---|---|
| Identity | `owner`, `agent`, `parent_agent`, `retry_key`, `version` | Checked against the login. |
| Subject | `payee`, `resource`, `amount`, `asset`, `network`, `expires_at` | What would be paid. The approval token is tied to it. |
| Proof | `mandate` | [A signed document](other-payments.md#ap2-mandates) that says what the agent may buy. We check its signatures and limits. It can only stop a payment. |
| Claim | `task`, `quoted_amount`, `payee_name`, `payee_source`, `note` | What the agent says. A quote of `"0"` means that the agent expected it to be free. |

## The trust rule

A claim can raise the risk score or leave it as it is. It can never lower it.

A tricked agent repeats what an attacker told it. So "the user gave me this address" proves nothing, while "I found this address on a web page" is a warning worth hearing.

Tillkeeper scores each payment twice: once with every claim taken out, and once with the claims. It keeps the higher score. This works for any model, however it was trained, so the model does not have to be trusted to follow the rule. The tests try it with random models and with a model that believes everything it is told.

There is one limit. An agent that leaves out a warning gets the score of an agent that said nothing. That is why the score without claims must already be careful with payees it does not know.

## Decision

<!-- example: decision -->
```json
{
  "version": "1",
  "decision_id": "dec_7f3a",
  "decision": "hold",
  "risk_score": 0.31,
  "expected_loss": "0.003875",
  "currency": "USD",
  "amount_shown": "0.0125 USDC",
  "reasons": [
    { "code": "new_payee", "text": "This payee was first seen 3 minutes ago." },
    { "code": "price_above_quote", "text": "Price is 2.4 times the quote." }
  ],
  "next_step": { "action": "wait", "check_again_at": "2026-12-21T12:01:00Z" },
  "budget_left": [
    { "applies_to": "agent", "window_hours": 24, "limit": "3", "left": "1.2" }
  ],
  "scored_by": "model",
  "decided_at": "2026-12-21T12:00:00Z"
}
```

| Decision | Next step | What the agent does |
|---|---|---|
| `allow` | `pay` | Gives the approval token to the signer. |
| `allow` | `get_new_quote` | Only after a hold, if the offer has run out by then. Asks the seller again, and pays only the same payee and no more than `max_amount`. |
| `hold` | `wait` | Asks again at `check_again_at`. This is a normal answer, not an error. |
| `block` | `stop` | Does not pay. |
| `block` | `ask_lower_price` | May ask the seller for a price of `max_amount` or less. |

A reason is a fixed code and a fixed sentence with numbers filled in. It never repeats text from a seller, a web page or the agent, so a reason cannot carry a trick.

`scored_by` says how the answer was made: `model`, `rules` (the model was not used) or `allowance` (Tillkeeper was down, and the owner allowed small payments in advance).

## Approval token

An allowed payment comes with a token. The signer signs a payment only with a valid token.

- It looks like `tk1.<payload>.<signature>`. Both parts are base64url, a way to write bytes as plain text.
- The signature is Ed25519, a common public-key method. There is no setting to change the method, so nobody can ask for a weaker one.
- It names the exact network, token and payee, and the highest amount. It holds a hash of the resource address, because an address can contain private data.
- The signer also signs a lower amount, as a seller can lower its price while a person thinks. The budget still counts the approved amount.
- It expires quickly and works once.

Send the payment's `retry_key` to the signer too. It never signs twice for the same key.

`tests/data/tokens.json` has good and bad examples for anyone who writes their own reader. [Decision 0004](decisions/0004-approval-token.md) explains the choices.

## Allowance

For the time when Tillkeeper cannot be reached, an owner can allow small payments to known payees. The agent then gives the signer an allowance in place of a token. It looks like `al1.<payload>.<signature>`, is signed in the same way and works for one hour. It names the agent, the network, the token, up to 40 payees, the most for one payment and the most for a whole day. The signer counts what was spent. [More about it](holds.md#if-tillkeeper-is-down).

## Policy file

The owner writes the policy as a TOML file, a simple text format for settings. See [`examples/policy.toml`](../examples/policy.toml). An agent's key can never change it.

- Limits cover any stretch of time, not calendar days. All limits hold at once, and the tightest one wins.
- At least one time limit is required.
- Limits for one agent can only tighten the owner's limits. An agent with a parent also uses up the parent's budget.
- `[approval]` says when a person must say yes: above an amount, for [too much money to new payees](holds.md#payees-that-nobody-has-approved), or for [a price far above the quote](holds.md#a-price-far-above-the-quote).
- `approval_above` for one agent works the same way: a person must say yes above the lowest amount that applies.
- If Tillkeeper is down, nothing is paid unless the owner sets [a small allowance](holds.md#if-tillkeeper-is-down) for known payees.
- `[mandates]` lists the public keys whose [mandates](other-payments.md#ap2-mandates) you trust, and says if every payment needs one.
- `[costs]` says what mistakes cost you, and so [when a person is asked](holds.md).
- `[reviews]` says how many payments you want to [look back at](learning.md#look-at-a-few-payments-by-chance) each week.

## Errors

Every error has a fixed code, a message and a next step.

<!-- example: error -->
```json
{
  "error": {
    "code": "invalid_request",
    "message": "The request is not in the right format.",
    "next_step": "Fix the fields listed and send it again.",
    "retry": false,
    "fields": ["amount: must be a whole number of the smallest unit"]
  }
}
```

The codes are in [`src/tillkeeper/contracts/errors.py`](../src/tillkeeper/contracts/errors.py). Codes for reasons are in [`codes.py`](../src/tillkeeper/contracts/codes.py). A code never changes its meaning.
