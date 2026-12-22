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

**No single owner may teach it much.** All lessons of one owner together count for at most a fifth of all lessons, if there are enough other owners. Otherwise somebody could call their own attack "fine" many times, and then use it on others. This is [not enough by itself](#what-if-an-owner-lies), so a new model must also pass the tests below.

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

This starts a part that trains once a week. It does nothing if there are fewer than 20 new lessons. It needs 8 GB of memory while it trains. The first time took 25 minutes on our machine with 4 cores, because it simulates the worlds first.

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

## Does it work?

We tried it with attacks that the model had never seen. We left one type of attack out of the training. Then people noticed some attacks of that type in other simulated worlds, and marked one payment of each as wrong. After training again, this share of attacks of that type was caught in worlds that no model has seen:

<!-- table: learning-new -->

| Type of attack left out | 0 noticed | 1 noticed | 3 noticed | 10 noticed | 20 to 30 noticed |
| --- | ---: | ---: | ---: | ---: | ---: |
| Runaway agent | 0% | 0% | 0% | 14.3% | 33.3% |
| Swapped payee | 20% | 20% | 16% | 18% | 22% |
| Creeping price | 23.7% | 26.3% | 27.6% | 40.8% | 53.9% |
| Overcharge | 34.9% | 34.9% | 38.4% | 40.7% | 40.7% |
| Fake seller | 39.5% | 39.5% | 42.1% | 42.1% | 48.7% |

<!-- end -->

**It learns slowly.** One to three noticed attacks changed almost nothing. After 20 to 30, two types were caught much more often: a runaway agent and a creeping price. A swapped payee was not caught more often at all. So do not count on learning to stop something new. The limits, and a question for every new payee, work from the first day.

Each number is the average of two tries with other noticed attacks, on 25 to 43 attacks of that type. So a difference of a few points means nothing.

**What this leaves out:** here, people were always right about what they noticed. In real life they miss some attacks and are wrong about others. And a real new attack may look less like the noticed ones than two simulated attacks of the same type do.

### How much should one lesson count?

We tried three weights. After 10 noticed attacks of a type, on the worlds that also set the limits, it made hardly any difference. We use the middle one, which is about the weight of one simulated attack.

<!-- table: learning-weights -->

| One lesson counts as much as | Left-out type caught | Other types caught |
| --- | ---: | ---: |
| 50 honest payments | 25.9% | 71.8% |
| 150 honest payments | 27.3% | 72.2% |
| 450 honest payments | 27.8% | 71.7% |

<!-- end -->

### What if an owner lies?

One owner calls many attacks "fine" that the model already knows. The fifth that one owner may teach is enough to do harm:

<!-- table: learning-liar -->

| Type of attack | Lies | Caught before | Caught after | Stopped by the tests |
| --- | ---: | ---: | ---: | ---: |
| Runaway agent | 26 | 76.2% | 69% | 5 of 5 |
| Swapped payee | 22 | 80% | 52% | 5 of 5 |
| Creeping price | 20 | 84.2% | 68.4% | 0 of 5 |
| Overcharge | 30 | 51.2% | 55.8% | 0 of 5 |
| Fake seller | 29 | 65.8% | 50% | 3 of 5 |
| No lies | 0 | - | - | 1 of 20 |

<!-- end -->

"Stopped by the tests" says how often the test for each type of attack would keep such a model away, against five models that were told only the truth.

- **Most of the damage is found, but not all.** Two of the types that the model forgot are always stopped, and one in most cases. The lies about a creeping price are never stopped, because on the worlds that decide, the model lost less than 10 of 100.
- **Without lies, 1 of 20 models is stopped by mistake.** Then the old model stays, and nothing is lost but a week.
- **We chose the 10 of 100 after we saw these numbers.** With other lies it may work less well.
- If you are the only owner, nobody else can teach your model.

## What it cannot do

- **It needs people who look.** Without answers there is nothing to learn from.
- **It is slow.** A new model decides after a week at the earliest. Against an attack that is going on, use [a stop switch or a limit](runbook.md).
- **It has never learned from a real payment.** We will not know if the weights above are right until it has.
