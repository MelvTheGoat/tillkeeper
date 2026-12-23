# 0024: The public website runs on one small server

Date: 22 December 2026

## The question

The website and its sandbox should be on the internet, on test money, for little money and little work. Where and how?

This is a proposal. **Nothing has been created,** and nothing will be until the owner of the project says yes.

## What we suggest

1. **One virtual machine at AWS with 2 cores and 4 GB of memory,** in the region us-east-1. It runs the same containers as `make playground`. `infra/` describes it for [Terraform](../glossary.md), a program that creates cloud parts from files.
2. **Caddy ends HTTPS.** It gets and renews the certificates by itself.
3. **The server makes its own keys** when it first starts, and puts them into AWS Secrets Manager. No person sees them, and they are neither in this repo nor in the files that Terraform writes. On the machine they are only in memory.
4. **No SSH.** The only open ports are 80 and 443. People log in through AWS Session Manager.
5. **A picture of the data disk every 6 hours,** kept for a week.
6. **AWS calls the website and the API from outside every 30 seconds** and sends an e-mail if they do not answer. The server counts the alerts that are on, and sends that number every 5 minutes. If no number comes, that is an alert too.
7. **The branch `main` deploys itself after all checks are green.** GitHub gets the right to start one fixed command on this one server, for a few minutes, and only for commits that are on `main`.

It costs about $42 a month:

| Part | A month | Source |
|---|---:|---|
| Machine, t3.medium, $0.0416 an hour | $30.37 | [DoiT](https://www.doit.com/compute/spot/us-east-1/t3.medium) |
| Two disks, 60 GB together, $0.08 for each GB | $4.80 | [AWS](https://aws.amazon.com/ebs/general-purpose/) |
| Internet address, $0.005 an hour | $3.65 | [AWS](https://aws.amazon.com/vpc/pricing/) |
| Two uptime checks over HTTPS, $1 each | $2.00 | [AWS](https://aws.amazon.com/route53/pricing/) |
| One secret | $0.40 | [AWS](https://aws.amazon.com/secrets-manager/pricing/) |
| Backups, $0.05 for each GB. We guess 20 GB | $1.00 | [AWS](https://aws.amazon.com/ebs/pricing/) |

A month has 730 hours here. Prices are from 22 December 2026, without tax. Not in it: a domain, an AI model for "Break it", and traffic above what AWS gives for free.

## What else we looked at

- **A database, a load balancer and containers that the cloud runs for us.** That survives the loss of a machine, and it is what we would take for [real use](../operations.md). For a demo with test money, it would cost several times as much.
- **A cheaper host for the machine.** Possible, because only the Terraform files belong to AWS. But then keys, backups, uptime checks and the login without a password would be four services instead of one.
- **Build the images in CI and let the server fetch them.** The server would need less memory, but the images would be public packages. Publishing those is a decision of its own.

## What it costs us

- When the machine stops, the website is gone until it is back. Each new version means a short break.
- After a loss of the disk, up to 6 hours of the sandbox are lost.
- The test chain lives in memory. After a restart, it begins again with fresh test money.
- The server builds the images itself, which takes some minutes.
