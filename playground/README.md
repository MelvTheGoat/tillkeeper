# Playground

The service behind the parts of the website that visitors can try. It is not part of Tillkeeper itself. It uses test money only.

- **A sandbox for each visitor.** A made-up owner with an agent that shops. [`guests.py`](src/tillkeeper_playground/guests.py)
- **Break it.** A visitor writes a page or a message, and an AI agent reads it. If it wants to pay the visitor, it gets the same text again, and nobody checks its payments. So the visitor sees both. [`tries.py`](src/tillkeeper_playground/tries.py)
- **Live agents.** Now and then, one of our own agents goes shopping. [`app.py`](src/tillkeeper_playground/app.py)

It also holds [`rig.py`](src/tillkeeper_playground/rig.py), which runs one agent against the real service and signer. [The live agent tests](../docs/live-agents.md) use it too.

## Limits

| What | Limit |
|---|---|
| Sandboxes | 5 an hour for each visitor, 300 a day in all |
| Tries | 6 an hour for each visitor, 500 a day in all, 10 waiting at a time |
| AI model | `PLAYGROUND_TOKENS_A_DAY` tokens, 2 million if you do not set it |

**What we keep about visitors:** how many tries there were, how many tricked the agent, how many of those we stopped, and how many sandboxes were opened. A sandbox is removed after a day, with everything in it. What somebody wrote stays in memory until the last 200 tries push it out, and only that visitor gets it back. We count visits with a fingerprint of the internet address, for one day at most.

## Run it

`make playground` starts everything on your machine: the service, a test chain, the demo agents and the website on http://127.0.0.1:3300. "Break it" and the live agents need [an AI model](../demo/README.md). The sandboxes work without one.

Only the website should reach this service. It has no login.

It needs the database user that owns the tables. Removing a sandbox also removes its lines from the event log, which is closed to everybody else.
