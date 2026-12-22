# Other ways to pay: mandates, cards, bank files and pay per check

Tillkeeper started with x402. The same check also works for other payments. A small reader, called an adapter, turns each kind into our one [payment format](contracts.md#payment-request). An adapter only reads. The limits, the rules, the risk model and the holds are the same for all of them.

| Kind | How it reaches Tillkeeper | Can the agent skip the check? |
|---|---|---|
| [x402](x402.md) | A client library or the gateway | No, if only the signer has the wallet key |
| [Card payment](#cards) | The card company asks our card gateway | No |
| [Bank file](#bank-files) | You check the file before you send it | Yes, if the agent can send files to the bank itself |
| [AP2 mandate](#ap2-mandates) | Comes with any of these payments | It only adds to the check |

**Test money only.** The card gateway declines every message about real money.

We tested these with files, keys and messages that we made ourselves after the public descriptions. No card company, bank or AP2 partner has tested them with us.

## One budget for everything

An owner's limits are in one currency. If your policy says `USD`, then test USDC, dollars on a card and dollars from a bank account all count towards the same limits. Tillkeeper does not change one currency into another. It blocks what is not in your policy, so list what your agents may use:

```toml
currency = "USD"

[[assets]]
network = "eip155:84532"
asset = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"

[[assets]]
network = "card"
asset = "USD"

[[assets]]
network = "bank"
asset = "USD"
```

## Cards

A company can give an agent a virtual card, and set a web address that the card company asks before each payment. We read the format of Stripe Issuing. Stripe waits 2 seconds for an answer. After that, your settings there decide, so set them to decline.

`tillkeeper cards` starts the card gateway on port 8403. It needs two settings, and `TILLKEEPER_URL` if the service runs elsewhere:

- `TILLKEEPER_CARDS`: a JSON file that gives each card the key of its agent, such as `{"ic_123": "the agent's key"}`. Keep it private.
- `TILLKEEPER_CARD_SECRET`: the secret with which the card company signs its messages.

Then let the card company send `issuing_authorization.request` to `/cards` on that address.

What happens:

- **We check the signature first.** A message that is forged or older than 5 minutes gets no answer.
- **The payee is the number that the card network gave the shop.** A shop picks its own name, so the name counts only as text that nobody has checked.
- **No answer from Tillkeeper within 1.5 seconds means no.** So does a card that we do not know.
- **A held payment is declined at first,** because no person answers in 2 seconds. After a yes, the next try of the same shop with the same amount goes through, once.
- **A question for 0 is fine.** Shops use it to see if a card is valid.

What it does not do:

- **It cannot stop everything a shop does.** Stripe says that restaurants, taxis and car rentals may take more than was approved, and that some shops take money without asking at all. Nobody can block these payments. You can only complain about them afterwards.
- It does not hear if a payment was taken back later. The money stays counted in your budget.
- It remembers held payments only while it runs. After a restart, a person must answer again.
- If a shop asks for more money later, that is a new question, and Tillkeeper checks it.

## Bank files

Companies often send their bank one file with many payments. The common format is pain.001, a part of the standard ISO 20022. Tillkeeper reads such a file and checks each payment. [`examples/bank-payments.xml`](../examples/bank-payments.xml) is a made-up one:

<!-- test: 20 -->
```bash
tillkeeper check --format bank --file examples/bank-payments.xml --dry-run
```

With our [example policy](../examples/policy.toml) the answer is `block`, because that policy allows only test USDC. The exit code is that of the strictest answer in the file, so let your script send the file only after exit code 0.

- **The payee is the account number,** never the name. For an IBAN, an international account number, we check the check digits.
- **A file that does not add up is refused as a whole.** So is one with a payment in a currency that we do not know, or with parts of XML that can load other files.
- **The same file gives the same answers.** Checking it twice does not count the money twice.
- **Nothing forces a file through this check.** Do not give the agent the login for the bank. Let the program that checks the file send it.
- **Use `--dry-run` first.** Without it, each allowed payment counts towards the budget, also if you never send the file. We cannot see what a bank did, so we count it as spent.

## AP2 mandates

AP2 (Agent Payments Protocol) lets a person sign what an agent may buy. Such a signed document is a mandate. We read version 0.2.

There are two kinds. An open mandate sets limits, such as "at most $50, only at these two shops, once a month". A closed one is for one exact payment. An agent usually shows both: the open one, signed for the person, and the closed one, signed with a key that the open one names.

Give Tillkeeper the public keys whose mandates you trust:

```toml
[mandates]
required = true # block every payment that has no mandate

[[mandates.keys]]
kid = "the name of the key"
x = "..."
y = "..."
```

The agent then sends the mandate in the field `mandate` of its [payment request](contracts.md#payment-request). Tillkeeper checks:

1. every signature, up to a key that you trust,
2. that no part has expired,
3. that the payee, the amount and the currency are those of this payment,
4. every limit in the open mandate, also over time: a budget, or one payment a month,
5. that this closed mandate was not used before.

**A mandate can only stop a payment.** A good one never makes another rule less strict. Your limits stay, and so does the question to a person.

A mandate can name a person or a card. We store it with the payment, but leave it out of logs, webhooks and the page where people answer. If Tillkeeper is down, nothing can check a mandate. So a policy with `required = true` cannot also allow [payments while it is down](holds.md#if-tillkeeper-is-down).

### Where we are stricter than AP2

AP2 0.2 leaves some points open. A mandate that is refused by mistake costs an honest payment. One that is accepted by mistake costs money. So we take the stricter meaning:

| Open point | What we do |
|---|---|
| The format lets an agent leave out parts of a mandate | We block it if the part that is missing could be a limit |
| A limit that we do not know | It counts as not kept. AP2 says the same |
| "Monthly" is not defined as a number of days | At least 28 days must lie between two payments. For a week it is 7, for a quarter 89, for a year 365 |
| Amounts are whole numbers of the smallest unit, but some examples have a decimal point | We refuse a decimal point |
| Which ways to sign are allowed | Only ES256, a common public-key method |
| The names for the parts of a chain changed between two drafts | We accept both |
| `payment.reference` names the shopping basket | We cannot check it, because nobody shows us the basket. Whoever takes the payment must do that |

The other half of AP2, the checkout mandate, is about the basket. We do not read it.

## x402 messages without a library

A program that has only the seller's message can ask about it too:

<!-- test: 0 -->
```bash
echo '{
  "x402Version": 2,
  "accepts": [{
    "scheme": "exact",
    "network": "eip155:84532",
    "amount": "12500",
    "asset": "0x036CbD53842c5426634e7929541eC2318f3dCF7e",
    "payTo": "0xabababababababababababababababababababab"
  }]
}' > message.json
tillkeeper check --format x402 --file message.json --dry-run
```

The message is the JSON inside the `PAYMENT-REQUIRED` header. We check the first offer in it.

## Pay per check

An agent without an account can pay for one check over x402, with test USDC. `POST /v1/paid-checks` takes the same fields as a normal check, without `retry_key` and what an agent says about itself. The first answer is "402 Payment Required" with the price. Any x402 client then pays by itself.

**The answer is advice.** There is no approval token, and our signer pays nothing for strangers. Without an account we do not know the agent's limits, its budget or what it usually does, and the answer says so. It holds:

- what the rules say that need no account: a payee on a sanctions list, an offer that has expired, a price far above the quote, and secrets or personal data in the text,
- [the public facts about the payee](forecast.md#how-much-a-payee-can-be-trusted).

The order is fixed: check the payment, work out the answer, take the money, show the answer. So nobody pays for an error of ours, and nobody sees an answer without paying. One gap is left: if the facilitator takes the money but its reply gets lost, the agent has paid and gets an error. A facilitator is a service that puts a signed payment on the blockchain. We store nothing about these checks.

It is off unless you set:

- `TILLKEEPER_PAID_CHECKS_WALLET`: the address that gets the money, with its capital letters.
- `TILLKEEPER_PAID_CHECKS_FACILITATOR`: the web address of a facilitator for the test network.
- `TILLKEEPER_PAID_CHECKS_PRICE`: in USDC. It is 0.001 if you leave it out. That is a guess. Nobody has bought one yet.

`make demo` shows it on a local test chain.
