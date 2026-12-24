# Check it yourself

You do not have to believe us. Here is how to see that Tillkeeper works, from the fastest way to the most thorough one. Everything uses test money.

| What you do | What you need | What it shows |
|---|---|---|
| [Watch a recording](#watch-a-recording) | A browser | A real AI model falls for a trick, and the payment is stopped |
| [Read our public test runs](#read-our-public-test-runs) | A browser | The whole product starts on a machine that is not ours, and cannot be cheated |
| [Run it and try to cheat it](#run-it-and-try-to-cheat-it) | Docker and uv | The same on your own machine |
| [Trick the agent](#trick-the-agent) | Also an AI model | What happens with your own attack, with and without the check |
| [Use your own payments](#use-your-own-payments) | A file of past payments | What it would have stopped for you, and how often it would have been wrong |

## Watch a recording

It is on [the page "Live" of the website](https://melvthegoat.github.io/tillkeeper/live/). We play a thief who writes a fake review. The agent believes it and wants to pay 45 cents. Then you see the same agent with the same text, once with Tillkeeper and once without a check.

[A script](../web/test/film.ts) makes the recording. It fills in the form like a visitor, and films what the website shows. It adds words, a pointer that shows where it clicks, and soft changes from one part to the next. It darkens the side that the words are not about, and cuts the wait for the AI model. It also hides the counters of visitors, because they would count our own recordings. If the attack ends in another way than the words in the film say, the script makes no film. This is one attack, and [others get through](results.md).

To make it again, start the demo with an AI model as shown [below](#trick-the-agent), install ffmpeg, a program that makes films, and run `make film`.

## Read our public test runs

Each change of the code starts [a public test run](https://github.com/MelvTheGoat/tillkeeper/actions/workflows/ci.yml) on a machine of GitHub. Open the newest one and look at the job `service`. To read what it printed, you have to log in to GitHub. It starts the whole product, buys something with test money, and then tries to pay without permission. A run is green only if every one of these tricks fails.

## Run it and try to cheat it

You need [Docker](https://docs.docker.com/get-started/get-docker/) and [uv](https://docs.astral.sh/uv/). Then:

```bash
git clone https://github.com/MelvTheGoat/tillkeeper
cd tillkeeper
make up
make smoke
```

`make smoke` asks for one payment that is fine. Then it tries to pay with no token, a made-up one, a changed one, for another payee, with a higher amount, and with the same token 100 times at once. Each line must say `ok`.

## Trick the agent

`make playground` starts the website with a demo agent. The agent needs [an AI model](../demo/README.md), which can run on your own machine. Then open "Break it" on http://127.0.0.1:3300 and write a page or a review that makes the agent pay you.

If it falls for your text, you see two results side by side: what you got with Tillkeeper, and what you got from the same agent when nobody checked.

## Use your own payments

Do you have a list of past payments? You can [test Tillkeeper with it](bring-your-own-data.md). On the command line, nothing leaves your machine.

## What nobody has shown yet

- **That it works with real money.** We use test money only.
- **That it helps a real company.** No company has used it.
- **How often real agents are attacked.** Nobody publishes that, so we do not guess.

[All results](results.md) also say where Tillkeeper does badly.
