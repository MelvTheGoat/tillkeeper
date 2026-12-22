# 0021: Learn from what became of payments, slowly and with tests

Date: 22 December 2026

## Save what the model saw

With every decision we save the numbers that the model used, less than 1 kilobyte. A new model learns from exactly these.

- **Why not work them out again later?** That would need every fact as it was at that moment. One mistake there, and the model learns from the future. With the saved numbers this cannot happen.
- **They cannot be mixed up.** The list of numbers has a fingerprint. If a later version uses another list, the old rows are left out.

## Nobody can talk the model into trust

A seller or an agent can only make a payment look worse. Only a person can say that a payment was fine. One owner can give at most a fifth of the lessons. This follows [the rule for claims](0004-approval-token.md), and tests check it.

**That share alone does not stop a liar.** We let one owner call 20 to 30 attacks of a known type "fine". For four of five types, the new model then found fewer attacks of that type. The average over all types hardly moved, so our first test of a new model would have let it through. Now no single type may lose more than 10 of 100, against the live model and against the one that came with Tillkeeper. This stops most of these models, but [not all](../learning.md#what-if-an-owner-lies).

## Real lessons join the simulated ones

There will be few real lessons for a long time. A model trained only on them would forget most attacks. So we always train on the simulated worlds too, and give each real lesson about the weight of one simulated attack.

## A random sample, so that we know what we miss

People are only asked about odd payments. Without a sample of the normal ones, a model would learn that everything it never asked about was fine. Five payments a week cost a person about ten minutes.

## A model proves itself in silence

A new model judges real payments for a week, but only the worker sees its answers. We looked at two other ways:

- **Let it decide for a few customers first.** This finds more problems, but those customers carry the risk.
- **Test it only on old payments.** This is quicker, but it cannot show how the model behaves with today's payments.

The live model is a row in the database. All servers look at it every 10 seconds. That makes going back one command, without a new release.

## Prometheus and Grafana

Both are open, common and run anywhere. The dashboards are written by a short script, so that a change is easy to review. Tests check that each number on a dashboard exists, and that each alert has a part in [the runbook](../runbook.md). The numbers never name an owner, an agent or a payee.

They are served on a port of their own. It must not be reachable from the internet.

**The nightly run commits nothing.** It trains the model and works out the simulated results, and keeps the files for 30 days. Published numbers change only if a person looks at them first.
