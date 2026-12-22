# How the risk model learns

The first [risk model](models.md) learned only from simulated payments. Real ones will look different, and thieves change what they do. This page shows how Tillkeeper learns from what became of real payments, and how a new model is tested before it decides anything.

**We have no real outcomes yet.** Every result on this page is simulated.

## Where the truth comes from

After a payment, Tillkeeper collects what it can find out about it:

| What we hear or see | What it teaches | How far we believe it |
|---|---|---:|
| A person looks at a payment afterwards and says if it was fine | Fine, or wrong | 100% |
| A person says yes or no to a [question](holds.md) | Fine, or wrong | 50% |
| The seller sent the money back, and we saw that on the blockchain | Wrong | 50% |
| The agent complains about what it got | Wrong | 30% |
| The agent says that the payment failed, but the money left the wallet | Wrong | 30% |

If two of them disagree, the first one in the table counts. How far we believe each one is an assumption. It is in [one file](../src/tillkeeper/risk/outcomes.toml), and you can change it.

**An agent can only make things look worse.** If it says that all went well, we learn nothing from that, because a tricked agent would say the same. The same is true for a seller. A refund can teach the model that a payment was wrong, but nothing a seller does can teach it that one was fine.

**No single owner can teach it much.** All lessons of one owner together count for at most a fifth of all lessons, if there are enough other owners. Otherwise somebody could call their own attack "fine" many times, and then use it on others.

## Look at a few payments by chance

People are only asked about payments that look odd. So we would never hear about bad payments that looked normal. That is why Tillkeeper picks a few of the payments that were made, purely by chance, and asks a person to look at them:

```toml
[reviews]
payments_a_week = 5
```

`GET /v1/reviews` lists them. `POST /v1/decisions/{id}/review` with `{"fine": true}` or `{"fine": false}` answers. A person can also do that for any other payment, at any time. `payments_a_week = 0` switches it off.

We know how likely each payment was to be picked. A payment picked with a chance of 1 in 50 stands for 50 payments. This way the few answers tell us which share of all payments was wrong. It is the number "Wrong but paid" on the dashboard.

If a person says that a payment was wrong, the payee also gets a bad mark at once. The next payment to it looks riskier, long before a new model is trained.

## Train a new model

```bash
make trainer
```

This starts a part that trains once a week. It does nothing if there are fewer than 20 new lessons.

- **Real lessons are added to the simulated payments.** They do not replace them, because there are few of them. One lesson that we fully believe counts about as much as one simulated attack.
- **The model learns from what it saw then.** With every decision, the service saves the numbers that the model used. So training cannot use anything that was only known later, and it cannot work a number out in another way than the live service does.

## Test it before it decides

A new model has to pass all of these. There is no way around them, also not for a person:

| Test | It must |
|---|---|
| Simulated attacks | Find at least as many as the live model, minus 3 of 100. The worlds for this test are used for nothing else |
| Each type of simulated attack | Find at least as many of every single type as the live model, minus 10 of 100 |
| Simulated honest days | Hold a payment on at most 3 of 100 honest working days |
| Silent run | Judge real payments next to the live model for 7 days, and at least 1,000 of them. Its answers change nothing |
| Payments stopped | Stop at most 1.5 times as many payments as the live model, or half a payment of 100 more |
| Known outcomes | Not cost more than the live model, on payments where we know the truth. We only look at this from 20 such payments on |

The first two tests also compare it with the model that came with Tillkeeper. Otherwise it could get worse in many small steps.

The worker does the silent run in the background. No check has to wait for it.

```bash
make models
```

This lists all models and says which tests the new one has passed. If it is ready, a person lets it take over:

```bash
make promote MODEL=2027-01-04.0300 NAME=ada
```

All servers use it within 10 seconds. **One command goes back** to the model before:

```bash
make rollback NAME=ada
```

Every change is written down with the time and the name. If you prefer it, `scripts/retrain.py --promote` lets a model that passed everything take over by itself.

## What it cannot do

- **It needs people who look.** Without answers there is nothing to learn from.
- **It is slow.** A new model decides after a week at the earliest. Against an attack that is going on, use [a stop switch or a limit](runbook.md).
- **It has never learned from a real payment.** We will not know if the weights above are right until it has.
