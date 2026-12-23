# Security

## Report a hole

Please do not write the details into a public issue. Use **Report a vulnerability** on the [Security page](https://github.com/MelvTheGoat/tillkeeper/security) of this repository. If the button is not there, open an issue that says only that you found something, and we will agree on a private way.

It helps to say:

- which version or commit you looked at
- what somebody could do with it
- the steps to see it, against your own copy

One person looks after this project in their free time. You get an answer, but not within hours. When it is fixed, it goes into [the list of what we found](docs/threat-model.md#what-the-last-review-found), with your name if you want.

## What counts

The most serious holes are those that let an agent, a seller or a web page:

- get a payment approved that breaks a rule of the owner, or lower the risk with a text
- pay without an approval token, twice with one token, or more than was approved
- read or change something of another owner

[What we know already](docs/threat-model.md), with what is left open. A payment that the risk model did not find odd is not a hole. [We publish how often that happens](docs/results.md).

## Where you may try

Only on your own copy: `make up` or `make playground` starts one with test money. Please leave other people's servers, wallets and agents alone.

## Versions

Only the newest commit on `main` gets fixes. Do not use Tillkeeper with real money yet. [The README says why](README.md#known-limits).
