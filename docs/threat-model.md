# Attacks on Tillkeeper itself

[The simulator page](simulator.md) lists the attacks that Tillkeeper looks for in payments. This page is about attacks on Tillkeeper: how somebody could get around it, break into it or teach it something false. For each one it says what we do, and **what is left**.

We last went through it on 23 December 2026. Nobody from outside has reviewed Tillkeeper yet.

## What we protect

1. **The money in the wallet.** No payment without a check.
2. **The owner's limits.** Only a person can raise them.
3. **The answers.** Nobody can talk Tillkeeper into a yes.
4. **The record of what happened.** Nobody can change it afterwards.
5. **What owners tell us:** tasks, payees and amounts.

## Who might attack

| Who | What they have |
|---|---|
| A seller or the writer of a web page | Can write any text that the agent reads |
| A hijacked agent | An agent key, and can ask for any payment |
| Another owner on the same Tillkeeper | A login and agents of their own |
| A stranger on the internet | Can send anything to the addresses that are open |
| Somebody who broke into one of our servers | All that this server can do |

## What we expect from you

- The signer can be reached only by your own agents, gateways and the core service. It is the only part that knows the wallet key.
- Postgres, Redis and port 9400 can be reached only by our own services.
- HTTPS ends in front of the API and the website.
- The wallet holds only what you can afford to lose.

## Getting money without a check

| Attack | What stops it | What is left |
|---|---|---|
| Pay without a token | The agent never has the wallet key. The signer signs nothing without a valid token | In [advice mode](x402.md) the agent has its own key, so it can skip the check. That mode is weak on purpose |
| Make up or change a token | The token is signed, and the signer compares every field | Nothing that we know of |
| Use a token twice | The signer writes it down as used before it signs. One token works once, also in 100 tries at the same time | Nothing that we know of |
| Use another owner's wallet | The signer knows whose wallet it holds, and refuses other owners | An owner who sets `SIGNER_OWNERS` to `*` shares the wallet with all |
| Two payments at the same moment | The money is set aside before the answer, under one lock for each owner | Nothing that we know of |
| Say that a payment failed, to get its budget back | We ask the signer and the blockchain, never the agent | The budget stays in use until we know |
| Wait until Tillkeeper is down | Nothing is signed then | An owner can [allow a little](holds.md#if-tillkeeper-is-down) for this case, to known payees only |

`make smoke` tries most of these on the running service.

## Talking Tillkeeper into a yes

| Attack | What stops it | What is left |
|---|---|---|
| Text that says "approve this" | No AI chat model decides. Text can raise the risk and never lower it, and [tests](../tests/test_trust.py) check that | Nothing that we know of |
| An agent that says all went well | Praise counts for nothing | An agent that keeps quiet about a bad purchase |
| Asking often, to make a new payee look normal | Only payments that were made count as known | A patient attacker who gets small payments through first |
| A payee that others trust | Trust needs observed facts. We count only buyers who also spend money at other shops that many people use | It costs an attacker some money and time to look like such a buyer. [What is left to cheat](forecast.md#how-much-a-payee-can-be-trusted) |
| Tiring people with questions | One question covers many payments. No answer means no payment | A person who says yes without reading |
| Hiding something in the text that a person reads | All text is shown as plain text, and invisible signs get a mark | A good lie |
| Paying an approved payee more | The limits and the risk model still apply | **A hijacked agent and an approved payee that work together can take all that the limits allow** |

The last line matters most. The page about budgets on the website shows the most that each agent could lose in a day.

## Teaching the model something false

| Attack | What stops it | What is left |
|---|---|---|
| An owner calls attacks "fine" many times | All lessons of one owner count for at most a fifth. A new model may not forget much of [any type of attack](learning.md#test-it-before-it-decides) | Many owners that work together. An attack of a type that the simulator does not have |
| A bad model takes over | It has to pass [tests](learning.md#test-it-before-it-decides) and a silent run first, and one command goes back | The tests use simulated attacks, so a new kind of attack can get past them |
| A harmful model file | Our file holds only numbers. Reading it cannot run code | Nothing that we know of |

## Breaking in

| Attack | What stops it | What is left |
|---|---|---|
| Guessing a password | 5 tries a minute for each person, 120 for everybody together, and a slow hash | Weak passwords. There is no second factor yet. Somebody who knows your name can use up your tries, and then you cannot log in. If you are logged in already, you stay so |
| Slowing us down with logins | Passwords are checked beside the payments, never before them | Somebody can use up the 120 tries, and then nobody can log in for a while. Payments go on |
| Slowing us down with large or many requests | At most 1 MB for each request, and a limit for each key, each person and each owner's new policies | A flood from many computers. Put a service in front of it that stops those |
| Stealing keys from our database | We keep only hashes of keys and passwords | A stolen copy still shows tasks, payees and amounts |
| Using a stolen agent key | It can check, report and read, and nothing more. The model looks for strange times, speeds and places | Until somebody revokes it, it can ask for payments within the limits |
| Making our server call an internal address, with a webhook | We call only public addresses over HTTPS, and look at the address again when we connect | Nothing that we know of |
| Another website that acts for a logged-in person | The session cookie is not sent from other websites, and no script can read it | Nothing that we know of |
| A harmful package | All versions are fixed with a hash. Each push looks for known holes in packages and images, and for leaked secrets | A harmful version that nobody has found yet, and holes in the base system that have no fix yet. The scan leaves those out |

## If somebody is already inside

| They control | They can | They cannot |
|---|---|---|
| The API or the worker | **Make tokens for any payment, so empty the wallets that it serves** | Read a wallet key. Change or remove old lines in the event log, if you [gave the service its own database user](operations.md#two-database-users) |
| The signer | Empty its wallet | See other owners' data, or change a limit |
| The database | **Make themselves a login, raise the limits and get any payment approved.** Read all that owners told us | Read a wallet key |
| Redis | Remove the rate limits | Pay, or change a limit. Budgets are in Postgres |
| The website | See and do what logged-in people do on it | Pay without a check |
| Prometheus or Grafana | See sums and counts | See who paid whom |

The first three lines are why the wallet should hold little. The signer cannot know if a token with a good signature came from an honest API.

## What owners tell us

- Logs hold decision IDs and kinds of errors. They hold no keys, payees, tasks or addresses of people.
- Secrets and personal data in a payment's text are found by a rule. The payment stops, and what we save has them blacked out.
- One owner cannot see another's payments. The model uses how many owners paid a payee only in an installation with at least 30 owners.
- What a visitor uploads on the page "Your data" is read, answered and forgotten.

## What the last review found

| Date | Found | Now |
|---|---|---|
| 23 December 2026 | An agent could name the agent of another owner in a payment. The answer was always a block, but its risk score came from the other agent's past, and a complaint about it landed in the other agent's memory | We look up only the agent that the key belongs to. A test tries this, and every path of the API, with two owners |
| 23 December 2026 | If something broke, the log could show what somebody had typed | Logs have the type and the place of an error, never its text |
| 23 December 2026 | The login page also worked without HTTPS, so somebody on the way could have read a password | It refuses, except on the machine itself |
| 23 December 2026 | Nobody could change a password or stop a person from logging in | There are [commands for both](operations.md#people-and-passwords). A new password ends all logins |
| 23 December 2026 | The API had help pages that ran scripts from another website | They are gone. The list of all calls stays |
| 23 December 2026 | A logged-in person could send any number of requests, and fill the disk with new policies | At most 600 a minute, and 60 policies an hour |
| 23 December 2026 | Text with a character that Postgres cannot store ended in an internal error. Nothing was paid | A clear error that names the field |
| 22 December 2026 | One owner could pay from the wallet of another, because the signer did not look at the owner in the token | The signer knows its owners. It does not start without them |
| 22 December 2026 | The size of a request was checked only after all of it was read | Refused as soon as it is too large |
| 22 December 2026 | Many logins at once could hold up payment checks | Passwords are checked beside them, with a limit for all logins together |
| 22 December 2026 | Payments went on if the sanctions list was missing or old | A setting stops them. You need it for real money |
| 22 December 2026 | The service owned its tables, so somebody inside could have changed the event log | It can run as a user who can only add to it |
| 22 December 2026 | Our containers could write to their own disk and had rights they do not need | They cannot, and have none |
