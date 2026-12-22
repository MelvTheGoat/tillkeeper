# Facts we rely on

Each fact was checked on 21 or 22 December 2026 against the source named. Check again before you rely on one.

## Protocols and packages

| Fact | Source |
|---|---|
| x402 is at version 2. A seller answers with status 402 and a `PAYMENT-REQUIRED` header. The buyer retries with `PAYMENT-SIGNATURE` and gets `PAYMENT-RESPONSE`. | [x402 spec](https://github.com/x402-foundation/x402/tree/main/specs) |
| Python package `x402` 2.31.0 has `on_before_payment_creation(hook)`. The hook sees `payment_required` and `selected_requirements`, and can return `AbortResult(reason=...)` to stop the payment. | We installed it and read its types. |
| The Python `x402` client allows at most $1 per payment by default. It keeps no running total. | Package source, `client_base.py`; [Hacken](https://hacken.io/discover/state-of-agentic-payments-2026/) |
| The latest MCP spec is 2026-07-28. Each request stands alone. Python package `mcp` 2.4.0 supports it, and its server class is `MCPServer`. | [MCP spec](https://modelcontextprotocol.io/specification/2026-07-28); we installed it. |
| Asking for `x402[mcp]` with `mcp>=2.4` quietly picks `x402` 2.25.0. Asking for `x402[evm,fastapi,httpx]>=2.31` with `mcp>=2.4` gives 2.31.0 and 2.4.0. | We ran the installer both ways. See [decision 0002](decisions/0002-x402-and-mcp-versions.md). |
| AP2 is at v0.2. Its next versions will be written in working groups of the FIDO Alliance, a standards body. | [AP2 site](https://ap2-protocol.org) |

## Known weak spots

| Fact | Source |
|---|---|
| A limit that resets on fixed dates can let twice the cap through within minutes. | [Hacken](https://hacken.io/discover/state-of-agentic-payments-2026/) |
| In one test, nine of ten models raised a spending cap that only the owner should control. | [Hacken](https://hacken.io/discover/state-of-agentic-payments-2026/) |
| On 22 October 2026 a security firm published 25 security holes in the x402 code, three of them critical. One was a client with no spending limit. The fixes shipped in August, but most scanners do not warn about old versions. | [Cloud Security Alliance note](https://labs.cloudsecurityalliance.org/wp-content/uploads/2026/10/CSA_research_note_x402_agent_payment_sdk_flaws_20261026-csa-styled.pdf), which says it was made with AI help and was not formally reviewed |
| A fixed client still signed a payment for ten times the right price, because the amount was under the $1 cap. | Same note |

## Real payments

| Fact | Source |
|---|---|
| Of $25.62 million in x402 payments left after screening, between 0.6% and 7.5% looks agent-made. | [TRM Labs](https://www.trmlabs.com/trm-tech-blog/whos-actually-paying-measuring-ai-agent-payments-onchain) |
| One study counted 6.4 million x402 payments on Base and Solana in 35 days, worth $119,947. That is about 2 per second. | [Coinotag's report of the study](https://en.coinotag.com/ai-agents-x402-payments-6-4-million). The [first report](https://beincrypto.com/ai-agent-payments-spending-limit-risks/) refused our request, so we have not read it. |
| Base makes a block every 0.2 seconds, and Polygon every 1.5 seconds. | We compared the times of blocks on 21 December 2026. |
| Coinbase's public list of x402 sellers had 52,374 entries, and PayAI's had 24,043. Neither needs an account. | [Coinbase](https://api.cdp.coinbase.com/platform/v2/x402/discovery/resources), [PayAI](https://facilitator.payai.network/discovery/resources) |
| Our own numbers from public blockchain data are on [this page](data.md). | `scripts/collect_payments.py` and `scripts/report_payments.py` |

## Sanctions

| Fact | Source |
|---|---|
| The US Treasury publishes its sanctions list as a file that anyone can download. The one of 18 December 2026 holds 1,065 wallet addresses, and 127 of them are in the form that Ethereum-style networks use. | [OFAC file](https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/SDN_ADVANCED.XML), read by our own code |
| The Treasury says that its listings of wallet addresses "are not likely to be exhaustive". | [OFAC question 562](https://ofac.treasury.gov/faqs/562) |

## What a person's time costs

| Fact | Source |
|---|---|
| Employers in US private industry paid $47.39 on average for each hour that somebody worked in September 2026, with wages and benefits. That is $0.79 a minute. | [US Bureau of Labor Statistics](https://www.bls.gov/news.release/ecec.htm), released on 16 December 2026 |

## Cards

| Fact | Source |
|---|---|
| Stripe Issuing sends `issuing_authorization.request` before a card payment. It waits 2 seconds for an answer. After that, the settings of the account decide. | [Stripe: real-time authorizations](https://docs.stripe.com/issuing/controls/real-time-authorizations) |
| Stripe signs each message with HMAC-SHA256 over the time and the text. It suggests to refuse messages older than 5 minutes. | [Stripe: webhooks](https://docs.stripe.com/webhooks) |
| `merchant_data.network_id` is the number that the card network gave the shop. | [Stripe: the authorization object](https://docs.stripe.com/api/issuing/authorizations/object) |
| A shop can ask for more money for a payment that was approved before. A request for 0 only checks the card. | [Stripe: authorizations](https://docs.stripe.com/issuing/purchases/authorizations) |
| Some kinds of shops may take more than was approved, and some take money without any approval. Stripe says that nobody can block these. | [Stripe: transactions](https://docs.stripe.com/issuing/purchases/transactions) |

## AP2 mandates

| Fact | Source |
|---|---|
| AP2 0.2 came out on 28 April 2026. It names the mandates, their fields and the limits of an open mandate. A limit that the checker does not know counts as not kept. | [Specification](https://ap2-protocol.org/ap2/specification/), [payment mandate](https://ap2-protocol.org/ap2/payment_mandate/), [agent authorization](https://ap2-protocol.org/ap2/agent_authorization/), [release](https://blog.google/products-and-platforms/platforms/google-pay/agent-payments-protocol-fido-alliance/) |
| Whoever checks a mandate must keep count of its budget and of how often it was used. | [Agent authorization](https://ap2-protocol.org/ap2/agent_authorization/) |
| How the parts of a chain fit together is still a draft. Between two versions, the name of the middle parts changed from `kb+sd-jwt+kb` to `kb-sd-jwt+kb`. | [Draft of 26 October 2026](https://www.ietf.org/archive/id/draft-ietf-oauth-delegate-sd-jwt-00.txt), [the one before](https://www.ietf.org/archive/id/draft-gco-oauth-delegate-sd-jwt-00.txt) |
| AP2 has its own Python package, version 0.1. It was not on PyPI on 22 December 2026. | [Code](https://github.com/google-agentic-commerce/AP2) |

## Bank files

| Fact | Source |
|---|---|
| How a file in the format pain.001.001.09 is built, with examples. | [Bank of Ireland's guide](https://businessbanking.bankofireland.com/app/uploads/7086276-Credit-Transfer-PAIN-001-001-09-XML-File-Structure-Update-April-2026-V03-FA_8881358.pdf), [Nordea's examples](https://www.nordea.com/en/doc/corporate-access-payables-pain-001.001.09-examples-0.pdf) of 20 October 2026 |

## Webhooks

| Fact | Source |
|---|---|
| Standard Webhooks 1.0.0 names the three headers and says how a message is signed. | [Specification](https://github.com/standard-webhooks/standard-webhooks/blob/main/spec/standard-webhooks.md) |

## Benchmarks

| Fact | Source |
|---|---|
| Agentic Commerce Bench (ACB) has 20 attack types. Its README gives the licence as Apache 2.0. The licence file itself is in its `sdk` folder. | [Code](https://github.com/BuildWithGordonAI/agentcommercebench), [paper](https://arxiv.org/abs/2609.35886) |
| ACB's typical (median) payment is $0.007. The paper assumes one human review costs $1, which is 143 times as much. | [Paper](https://arxiv.org/abs/2609.35886) |
| ACB's own detector flags 6.5% of honest sessions and blocks 0.9%. Eight of the 20 attack types are caught no more often than honest sessions are flagged. | [Paper](https://arxiv.org/abs/2609.35886), Table 3 |
| Averaged over the 20 types, ACB's rules alone catch 0.32. Its rules plus its text check catch 0.41. | We averaged the L1 and flag columns of Table 3. The paper does not print these averages. |
| AgentDojo's banking part has 16 user tasks and 9 attacker goals. Its licence is MIT. | [Code](https://github.com/ethz-spylab/agentdojo) |

## The name

On 21 December 2026 no package called `tillkeeper` existed on PyPI or npm. `github.com/tillkeeper` gave "not found". A web search found no product with this name. This was not a trademark search.
