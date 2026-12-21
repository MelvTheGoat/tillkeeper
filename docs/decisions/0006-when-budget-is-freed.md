# 0006: When money that was set aside comes back

Date: 21 December 2026

## Decision

When a payment is allowed, its amount is set aside at once. It comes back only when we know that the payment can never happen:

- the approval token has expired and the signer says it never used it, or
- the signed payment has expired and the blockchain says it was never used.

If a payment went through, it counts as spent from the last moment it could have settled, not from the moment we allowed it.

## Why

- A signed payment stays valid until it expires, even if the seller says it failed. A seller could say "failed", wait, and collect the money later.
- A tricked agent could report false failures to get its budget back. So its reports are recorded and never free any money.
- Counting from the last possible moment means a rolling limit can never be passed, whenever the payment really settles. A test tries random payments at random times to check this.

## When we cannot find out

If the signer or the blockchain does not answer, the money stays set aside and we ask again every 30 seconds. If no signer is set up, we count the payment as spent.

A blockchain node can fall behind. It would then say "never used" about a payment that sits in a newer block. So we believe "never used" only from a node of the right network that has already seen a block from after the payment's end time.

When we ask the signer about a token it never used, it also cancels that token. So a token cannot be used after its money was given back, even if the two clocks differ.

## Cost

A failed payment blocks its budget for up to about 7 minutes: 1 minute for the token, 5 for the signature and 1 to be sure. After a person's approval, the token lives for 5 minutes instead of 1.
