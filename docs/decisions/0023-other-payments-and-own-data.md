# 0023: Adapters only read, and a mandate can only stop a payment

Date: 22 December 2026

## The question

Tillkeeper should check cards, bank files and AP2 mandates too, show people what it would have done with their own past payments, and sell single checks. How do we add this without a second set of rules, and without a new way around the check?

## What we decided

1. **An adapter turns a message into our one format, and nothing else.** All answers come from the same check. A new kind of payment is a new reader, not a new rule.
2. **A mandate can only stop a payment.** It is checked inside the service, because its budget must be counted together with the payment. A good one lowers no risk score and skips no hold, even though a person signed it: what a person allows an agent in general is not a yes to a strange payment.
3. **Where AP2 is not clear, the stricter meaning wins.** [The page](../other-payments.md#where-we-are-stricter-than-ap2) lists every such point.
4. **The card gateway is a program of its own.** The card company waits 2 seconds, and our service should not depend on its format. The gateway has only the keys of the agents, so it can do no more than they can.
5. **One report for past payments,** used by the command line and the website. It runs the same rules, model and costs as the live service.
6. **The website's visitors keep their names.** The browser gives payees and agents other names before it sends anything, and puts the real ones back into the report.
7. **A paid check needs no account and gives no approval.** A stranger has no limits with us, so a real "allow" would promise too much.

## What else we looked at

- **AP2's own Python package.** It also checks signatures and some limits. But it is not on PyPI yet, calls itself version 0.1, and asks for exact versions of four packages that we use in other versions or not at all. We already have a tested package for the signatures, so we wrote the rest and tested it against forged, changed and shortened mandates. When theirs is published, we should compare the two.
- **Work out the whole report in the browser.** Then nothing would leave it. But the model and the rules would need a second version in another language, and the two would drift apart.
- **Let a mandate replace the hold.** It would save questions. It would also make a stolen agent key worth more.
- **Sell full checks with a token.** Strangers would need limits, a wallet and a signer. That is an account.

## What it costs us

- Some honest mandates will be blocked, because we read them too strictly.
- A held card payment is declined first and must be tried again.
- The report on the website goes through our server, even though it never sees a name.
