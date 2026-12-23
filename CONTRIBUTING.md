# Help with Tillkeeper

A report of something wrong, or of a page that is hard to understand, helps as much as code. [Holes that a thief could use go here](SECURITY.md).

## Before a large change

Open an issue first and say what you want to change and why. Then nobody works for nothing. [The decision records](docs/decisions/) say why things are as they are.

## Start

You need [uv](https://docs.astral.sh/uv/), Docker, [Node.js](https://nodejs.org/) 22 or newer, and Chrome for the tests of the website.

```bash
make setup
```

```bash
make check
```

The first installs everything. The second runs what every change must pass: style, types, all tests and the website. It starts Postgres and Redis in Docker by itself. `make help` lists all other commands.

## What we ask of a change

- **One change in each commit.** The message is one sentence that starts with a verb, such as "Refuse a request that takes too long to arrive".
- **A test that fails without the change.** Never make a test weaker so that it passes.
- **Text cannot lower the risk.** What an agent, a seller or a web page writes may raise it or leave it as it is. [`tests/test_trust.py`](tests/test_trust.py) proves this rule.
- **Every number has a source.** It comes from a script in this repository or from a link. Results of simulated, test-network and real payments are never mixed.
- **Test money only.** No real keys, wallets or customers, not even in an example.
- **Simple English.** Short sentences, no advertising. A new technical term goes into [the glossary](docs/glossary.md).

If you change a format, run `make generate` and add the new files. A test checks this.

Your work gets [the licence of the project](LICENSE), Apache 2.0.
