# 0004: Our own short token format

Date: 21 December 2026

## Decision

The approval token is `tk1.<payload>.<signature>`, signed with Ed25519. It is not a JWT, the most common format for signed tokens on the web.

## Why

- A JWT names its own signing method. Attackers have used that to ask for a weak method or none. Our token has one method and no place to name another.
- The signature covers the exact bytes sent. The two sides never have to agree on how to write JSON.
- The signer reads it in about 40 lines with one well-known package.
- Only Tillkeeper makes these tokens and only the signer reads them, so a common format gains little.

The prefix `tk1` is part of what is signed. A new format would be `tk2`, and an old signer would refuse it.

## What the token does not do alone

A token could be sent twice. The signer remembers used tokens to stop that ([decision 0008](0008-how-the-signer-signs.md)).

## Cost

We keep two readers, one in the main package and one in the signer. Both are tested against the same examples.
