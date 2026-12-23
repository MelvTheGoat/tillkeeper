# Privacy

What this website knows about you, what Tillkeeper keeps when you run it yourself, and what protects it.

## The public website

[The public website](https://melvthegoat.github.io/tillkeeper/) is made of plain files. It has no accounts, no cookies, no tracking and no forms. Fonts, films and scripts come from the same place as the pages.

GitHub Pages serves it. GitHub [stores the internet addresses of visitors](https://docs.github.com/en/pages/getting-started-with-github-pages/what-is-github-pages#data-collection) for security. We do not see them.

## The whole website, on somebody's own server

The person who runs it is responsible for it. This is what our code does there:

| What you do | What is kept |
|---|---|
| Log in, or open a sandbox | One cookie with your session, for 12 hours. No script can read it. It is needed to log in, and it does nothing else |
| Try a sandbox | A made-up owner and its payments. They are deleted after a day |
| Write a text on "Break it" | The text stays in memory, until newer tries push it out. We save only how many tries there were, and how many worked |
| Send a file on "Your data" | Your browser reads the file and replaces the names in it. The server works out the report and saves nothing |
| Any of these | A fingerprint of your internet address, for a day at most, so that one visitor cannot use up all places. Nobody can turn it back into the address |

## Your own payments

If your agents ask Tillkeeper before they pay, it keeps every payment, every decision and a log. [How long, and how to delete it](operations.md#what-is-kept-and-for-how-long). Secrets and personal data that it recognises in a text are hidden before the text is saved. It cannot recognise everything, so do not put such things into a payment.

Addresses of wallets are public on the blockchain. We do not try to find out who owns one.

## What protects your details

| What | How |
|---|---|
| Your password | On the way: the website refuses a login without HTTPS. On the server: we store only a code that is slow to work out and cannot be turned back into the password. Guessing is slowed down |
| The keys of your agents | You see a key once. We store only a code of it. You can revoke it at any time |
| Your payments | Only people who log in for the same owner can see them, and an agent sees only its own. Each request is checked for that |
| The key of your wallet | It is only in the signer, a separate program. The website and the API never see it |
| Anything you type | It never gets into a log, not even when something breaks. Other websites cannot read our pages or press buttons on them |

The tests for this are in [`tests/`](../tests), [`signer/tests/`](../signer/tests) and [`web/test/`](../web/test).

## What does not protect them

- **Whoever runs the server can read the payments** in its database. So use a Tillkeeper of your own, or one of somebody you trust.
- **Tillkeeper does not encrypt the database.** Switch on encryption of the disk and the backups at your cloud provider. [What else a server needs](operations.md).
- **There is no second step after the password** yet.
- **Nobody from outside has examined our security.** We looked for holes ourselves, and [list what we found](threat-model.md#what-the-last-review-found).
- **Use test money only.** [Why](../README.md#known-limits).

## Something is wrong here

[This is how to tell us](../SECURITY.md), without telling everybody.
