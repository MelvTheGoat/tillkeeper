# 0010: How the client libraries connect to x402

Date: 21 December 2026

## Decision

x402 calls our library twice for each payment. In the "before payment" hook we ask for the check. In the step that makes the signed payment, we send the approval token to the signer. The library never holds a wallet key.

## Why

- Both are official ways to extend x402, so we do not change its code.
- If a program removes the hook, the second step has no approval and refuses. If it removes both, there is no key to sign with.
- The Python library does not need the large blockchain packages, because the signer does that work.

## Choices inside it

- **The address.** A seller sends its own address along with the price. We check the address that the program really asked for.
- **x402's own limit.** The x402 client has a limit of 1 dollar for each payment. `keeper.httpx()` and `keeper.fetch()` turn it off, as the owner's policy decides. `attach()` leaves your client's limits as they are.
- **Retries.** If a payment is held or the answer is lost, the library remembers its retry key in memory. The same order then goes on with the same payment. A program that may restart in between should give its own retry key.
- **Reports.** The library reports what the seller's receipt says. A seller can lie in a receipt, so this never frees any budget.

## Cost

There are two libraries to keep in step. They have the same tests.
