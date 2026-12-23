# What to do when something is wrong

A runbook says what an alert means and what to do about it. Every alert of Tillkeeper has a part here with the same name.

`make monitoring` starts Prometheus, which collects numbers and works out the alerts, and Grafana, which shows them. Open `http://localhost:3000`. There are three dashboards: the service, the money and the risk model. The alerts are listed on `http://localhost:9090/alerts`. Nothing sends them to you yet: connect your own Alertmanager for that, which is the part of Prometheus that sends messages.

"Look now" means that money, or the check itself, is at risk. "This week" means that it can wait for a working day.

**If you are not sure, stop the payments.** It costs nothing but time.

- If you run the installation, stop the signer. Then no agent of any owner can pay:

  ```bash
  docker compose stop signer
  ```

- If you are an owner, log in and use a stop switch. `POST /v1/stops` stops one agent, one payee or everything, with a body like `{"kind": "all"}` or `{"kind": "agent", "target": "research-bot"}`. The agents then get the answer `block`. `POST /v1/stops/remove` with the same body starts them again. [The website](website.md) has a button for each, on the page "Agents and keys".

## The service

### PartIsDown

*Look now.* The API or the worker does not answer Prometheus.

- **API:** no check is answered, so nobody can pay. An owner who [allows a little for that time](holds.md#if-tillkeeper-is-down) is the exception. The signer keeps that limit by itself.
- **Worker:** checks go on. But money that was set aside is not given back, held payments are not closed, and nobody is warned.

See why it stopped with `docker compose logs --tail 100 api` or `worker`, then start it with `docker compose up --detach`. The most common reason is the database.

### PartCannotBeReached

*Look now.* The worker cannot reach Redis or the signer.

- **Redis:** nobody can log in, so nobody can answer a question. Checks go on without a rate limit. The budgets still hold.
- **Signer:** approved payments are not signed. Their money stays set aside until we know what happened. Never give it back by hand.

### ChecksFail

*Look now.* More than 1 of 100 checks end with an error of ours. The agents do not pay then. Look at the logs of the API. If it started with a new version, go back to the one before.

### ChecksAreSlow

*This week.* 1 of 100 checks takes longer than a quarter of a second. Our goal is [50 milliseconds](service.md#how-fast-it-is).

Look at the number of checks each second first. If it is much higher than usual, find the owner with the most checks: one agent in a loop is the usual reason. If it is not, look at the processor time and the disk of the database.

### JobStopped

*This week.* A job of the worker has not finished without an error for a long time: 15 minutes, or 3 hours for the jobs that run once an hour. The logs of the worker say why.

| Job | What is missing without it |
|---|---|
| `settle` | Money set aside for payments that never happened is not given back |
| `allowances` | Payments made while the API was down are not in the books |
| `refunds` | Refunds are not confirmed, so the next model does not learn from them |
| `warnings` | Nobody hears about slow drains and budgets that run out |
| `webhooks` | Other systems get no messages |
| `reviews` | No payments are picked for people to look at |
| `forecast_checks` | We do not know how good the forecasts are |
| `silent_model` | A new model is not compared with the old one |
| `state` | The numbers on the dashboards are old |

### WebhooksDoNotArrive

*This week.* A message has waited for more than an hour, because the receiver does not answer. We keep trying for about three days. Tell the owner of the webhook.

## The money

### MoneyIsNotSettled

*Look now.* We should know by now if a payment happened, but we do not. The money still counts as used, so no limit can be passed. But an honest agent may run out of budget.

The usual reason is that the node cannot be reached. A node is the server that we ask about payments on the chain. Look for `could not settle` in the logs of the worker, and set another node with `TILLKEEPER_BASE_SEPOLIA_NODE`.

### SanctionsListIsOld

*Look now.* The list of sanctioned wallets is missing, or we could not look for a newer one for 2 days. Checks go on with the old list. If there is none, nobody is stopped because of sanctions. Set `TILLKEEPER_SANCTIONS_DAYS=2` and nothing is paid while the list is missing or nobody has looked for a newer one for 2 days.

`http://127.0.0.1:8400/health` shows the date of the list. The logs of the worker say why it could not be loaded.

### NobodyAnswers

*This week.* More than half of the questions got no answer in time, so those payments did not happen. Ask the people if they saw the questions. If there are too many, the policy can approve known payees, or the limit for questions can go up. Do not make the time to answer very long: an agent that waits all night helps nobody.

### ForecastsAreOff

*This week.* Fewer than 6 of 10 days were inside the forecast, and it should be 8 of 10. The limits still hold, but the warnings come too late or too early. Look for agents with a new task. If the forecasts are wrong for everybody, compare them with [the results on real payments](forecast.md).

## The risk model

### ModelFails

*Look now.* The model could not give an answer. Those payments were decided by the exact rules alone, which [catch far less](benchmarks.md). If it started with a new model, go back to the one before:

```bash
docker compose exec api python -m tillkeeper.service roll-back YOUR_NAME
```

All servers use the old model within 10 seconds. It is right to do this first and to ask why later.

### ModelStopsMore

*Look now.* More than 3 times as many payments are stopped as in the last 7 days.

1. Look at the reasons on the money dashboard.
2. If they are about one agent or one payee, this may be a real attack. Its owner should stop that agent, then look at what it bought.
3. If they are spread over many owners, the model is more likely wrong. Go back to the one before, as shown above.

### PaymentsLookDifferent

*This week.* One of the numbers that the model uses has a very different spread today than in the four weeks before. The measure is called PSI. 0 means no change, and above 0.25 is a large one.

This is often harmless: a new customer, a holiday or a new price. Look at the number on the dashboard for the model, and ask if there is a good reason. If not, or if the model also stops more or less than before, [train a new one](learning.md).

### WrongPaymentsGetThrough

*This week.* People looked at payments that were picked by chance, and more than 2 of 100 were wrong. This is our only way to see what the checks miss, so take it seriously.

Read the payments that people called wrong. If they have something in common, a rule or a limit helps at once. [A new model](learning.md) learns from them too, but slowly.
