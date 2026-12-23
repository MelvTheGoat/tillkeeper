# Run Tillkeeper on a server

[The first guide](service.md) is for your own machine. This page is about a server that others depend on. We have not run Tillkeeper in the cloud ourselves yet, so **treat this page as a plan that nobody has tried at full length**. It works with test money only: the signer refuses every other network.

A small version for one machine is [at the end](#a-small-version-on-one-machine).

## The parts

| Part | How many | Who may reach it |
|---|---|---|
| API | As many as you need. They share Postgres and Redis | Agents and the website, over HTTPS |
| Worker | One | Nobody, except Prometheus |
| Signer | **Exactly one for each wallet.** Its list of used tokens is in one file | Your own agents, gateways and the worker |
| Postgres | One, with backups | The API and the worker |
| Redis | One. It holds nothing that you need to keep | The API and the worker |
| Website | As many as you need | People, over HTTPS |

[What somebody can do who gets into one of them](threat-model.md#if-somebody-is-already-inside).

## Settings of the API and the worker

Both use the same settings, as environment variables.

| Setting | What it is |
|---|---|
| `TILLKEEPER_DATABASE_URL` | The address of Postgres, with user and password. Needed. If it is on another machine, add `?sslmode=verify-full` at the end, so that nobody in between can read along. Then `PGSSLROOTCERT` must name the file with the certificate of your provider |
| `TILLKEEPER_REDIS_URL` | The address of Redis. Needed. If it is on another machine, start it with `rediss://`, with two s |
| `TILLKEEPER_TOKEN_KEY_FILE` | The file with the key that signs approval tokens. Needed |
| `TILLKEEPER_WEBHOOK_KEY_FILE` | The file with the key for [webhooks](holds.md#webhooks). Without it there are none |
| `TILLKEEPER_SIGNER_URL` | The address of the signer. Without one, every approved payment counts as paid |
| `TILLKEEPER_SIGNER_SECRET` | The password that the signer knows as `SIGNER_CORE_SECRET` |
| `TILLKEEPER_SIGNERS_FILE` | For owners with [wallets of their own](#one-wallet-for-each-owner) |
| `TILLKEEPER_BASE_SEPOLIA_NODE` | The server that we ask about payments on the test network. If you leave it out, we ask a public one, which can be slow |
| `TILLKEEPER_LOCAL_CHAIN_NODE` | The same for a test chain on your machine |
| `TILLKEEPER_SANCTIONS_DAYS` | Pay nothing if the [sanctions list](decisions/0013-sanctions-list.md) is missing or nobody has looked for a newer one for this many days. Use `2`. If you leave it out, payments go on |
| `TILLKEEPER_CHECKS_PER_SECOND` | How many requests a key may make each second. 50 if you leave it out |
| `TILLKEEPER_METRICS_PORT` | Where [Prometheus](runbook.md) reads the numbers. Keep it inside your network |
| `TILLKEEPER_USD_PER_HOUR` | What all your machines cost in an hour, to show [the cost of 1,000 checks](cost.md) on the dashboard |
| `TILLKEEPER_PRIVATE_WEBHOOKS` | `yes` lets webhooks call addresses inside your network. Only if you trust all owners |
| `TILLKEEPER_PAID_CHECKS_WALLET`, `TILLKEEPER_PAID_CHECKS_FACILITATOR`, `TILLKEEPER_PAID_CHECKS_PRICE` | To [sell single checks](x402.md) to agents without an account. The first two are needed for that. The price is 0.001 USDC if you leave it out |
| `FORWARDED_ALLOW_IPS` | The address of the server in front that ends HTTPS. Without it, all agents seem to come from the same place, and the model cannot see if one moves |

## Settings of the signer

| Setting | What it is |
|---|---|
| `SIGNER_WALLET_KEY_FILE` | The file with the wallet key |
| `SIGNER_TOKEN_PUBLIC_KEY_FILE` | The file with the public half of the token key |
| `SIGNER_DATABASE_FILE` | Where to keep the list of used tokens. It must survive a restart |
| `SIGNER_CORE_SECRET` | The password for the worker |
| `SIGNER_OWNERS` | The owners who may spend from this wallet, with commas between them |
| `SIGNER_EXTRA_TOKENS_FILE` | More token contracts, for a test chain. Not needed |

## Keys

```bash
uv run python -m tillkeeper.service new-keys /path/to/folder
```

This makes three sets of keys. Put them into the secret manager of your cloud, and delete the folder. Give each part only the ones that it needs:

| File | Who gets it | If it is lost | If somebody stole it |
|---|---|---|---|
| `wallet.key` | The signer | The money in the wallet is lost. Keep a copy offline | Move the money to a new wallet at once |
| `token.key` | The API and the worker | Make a new set. Tokens that are not used yet stop working | Stop the signer first. Then make a new set, and start the signer with the new `token.pub` |
| `token.pub` | The signer | Same as above | It is public |
| `webhook.key` | The API and the worker | Webhooks get new secrets, so add them again | The same |

## Two database users

One user owns the tables. The API and the worker use another one with fewer rights. Then somebody who gets into the API still cannot change or remove lines in the event log.

Make the second user in Postgres:

```sql
CREATE USER tillkeeper_service PASSWORD '...';
```

Then run this as the user who owns the tables, before the first start and before each new version:

```bash
uv run python -m tillkeeper.service migrate --app-user tillkeeper_service
```

It brings the tables up to date and gives the second user its rights. The API and the worker start with the address of the second user.

## People and passwords

Only somebody who can run commands on the server can add people or change a password. There is no page for it yet. Each command reads the password from standard input, so that it never stands in a list of commands:

```bash
uv run python -m tillkeeper.service add-person acme bob < password.txt
```

| Command | What it does |
|---|---|
| `create-owner OWNER NAME POLICY` | Adds an owner with a first person and a policy file |
| `add-person OWNER NAME` | Lets one more person log in |
| `set-password OWNER NAME` | Gives a person a new password, and logs them out everywhere |
| `remove-person OWNER NAME` | Lets a person no longer log in. The keys that they made for agents still work, so [revoke](service.md#the-api) those that should not |
| `remove-owner OWNER --yes` | Removes an owner and everything about them |

A password has 12 to 256 characters. Each change except the last one is in the event log.

## What is kept, and for how long

| What | How long |
|---|---|
| Decisions, payments, answers and the event log | Until you remove the owner. Secrets and personal data that we recognise in a text are hidden before we save it |
| What each agent usually does | Until you remove the owner |
| Every version of a policy | Until you remove the owner |
| Logins | 12 hours |
| Names and password hashes | Until you remove the person |

Nothing older is deleted by itself, because you may need the past to explain a payment. `remove-owner` deletes it all, the event log too. So only the database user who owns the tables can do it, and backups keep a copy until they end. Stop all payments of that owner first, and wait a minute, until the last approval token has ended.

## One wallet for each owner

One Tillkeeper can serve many owners. If each has a wallet of their own, start a signer for each, and put its owner into `SIGNER_OWNERS`. Then tell the worker which signer belongs to whom, in a file like this:

```json
{
  "acme": { "url": "http://signer-acme:8401", "secret": "..." },
  "beta": { "url": "http://signer-beta:8401", "secret": "..." }
}
```

Give each signer its own secret. Owners who are not in the file use the signer from `TILLKEEPER_SIGNER_URL`, if there is one.

## HTTPS

Tillkeeper itself speaks plain HTTP. Put a server in front of the API and the website that ends HTTPS, for example the load balancer of your cloud. It must set `X-Forwarded-Proto` and `X-Forwarded-For`, and throw away what callers put there themselves.

## Backups

| What | How | After you bring it back |
|---|---|---|
| Postgres | Every day, and all changes in between, so that you can go back to any minute. Most clouds call this point-in-time recovery | Budgets have forgotten what was paid since the backup. Agent keys that were revoked since then work again, and stop switches are as they were. So stop all payments first, look at both, and wait for the longest time window of your limits |
| The signer's file | Stop the signer, then copy the file. Or use the `.backup` command of SQLite | See below |
| Keys | In the secret manager, and the wallet key offline too | Nothing |
| Redis | Not needed | Nothing |

**If the signer's file is lost,** keep the signer off for a few minutes before you start it with an empty one. A token lives for 60 seconds, so by then nobody can use an old one again. If an owner [allows a little for when we are down](holds.md#if-tillkeeper-is-down), wait an hour. And give back no money by hand: the worker asks the empty signer about the last payments, hears "never used", and frees their budget although they were paid.

**Try a backup before you need it.** A backup that nobody has ever brought back is a hope.

## Is it up?

Call `/health` on the API from outside, every minute. It reads from the database, so it fails if the database is gone. It also shows the date of the sanctions list. [The runbook](runbook.md) has all other alerts.

## A new version

1. Read what changed. New tables are added, and old ones stay.
2. Run `migrate` as shown above.
3. Start the new API next to the old one, then stop the old one.
4. Start the new worker. Then the signer: nobody can pay in the seconds that it needs.

To go back, start the old version again. The tables of the new one do no harm.

## When one database is not enough

All budgets are in one Postgres. We chose that because one place makes it simple to never spend twice. One 2026 study counted about 2 x402 payments a second on Base and Solana together ([source](https://en.coinotag.com/ai-agents-x402-payments-6-4-million)), and [our own test](service.md#how-fast-it-is) answered about 250 checks a second on one machine with 4 cores.

We would change something in this order, each time only if the load test shows that this part is the full one:

1. **The API is full:** start more of them.
2. **Postgres is full:** use a larger machine, then move old decisions and events to files.
3. **One owner is too much:** the payments of one owner wait for each other. Give a part of the agents their own owner with a budget of its own.
4. **Many owners are too much:** split the owners over several databases. No budget reaches across owners.
5. **Other systems need every event at once:** then a message system such as Kafka makes sense. We would fill it from the event log, so that no payment ever waits for it.

Nobody knows how many payments there will be later. So watch the number of checks on [the dashboard](runbook.md).

## A small version on one machine

For a public demo, one machine is enough. The folder `infra/` describes one at AWS, with HTTPS, backups and e-mails when something is wrong. [This record](decisions/0024-one-small-server.md) says what it costs and why it looks like this. We have started its containers on our own machine, but **not at AWS yet**.

`make infra` checks the files and creates nothing. To create the server, you need an AWS account, a domain and [Terraform](https://developer.hashicorp.com/terraform):

```bash
cd infra
terraform init
terraform plan -var domain=example.com -var email=you@example.com
```

Read what it would create. Then run the same line with `apply` instead of `plan`. **From then on it costs money.** After that:

1. Point your domain and `api.` in front of it to the address that Terraform shows.
2. Say yes to the e-mail from AWS, or no warning will reach you.
3. Wait. The server builds everything itself.
4. To let `main` deploy by itself, set the three variables from `terraform output github_variables` in the settings of the GitHub repo.

Keep the file `terraform.tfstate`. Terraform needs it to change or remove the server. It has no keys in it.

**To bring a backup back:** stop the server, make a disk from the newest snapshot in the same zone, attach it in the place of the old one, and start the server. Everything that must not be lost is on this disk, and the keys are in the secret manager. Then tell Terraform about the new disk with `terraform state rm` and `terraform import`. Nobody has tried this yet, so try it before you depend on it.
