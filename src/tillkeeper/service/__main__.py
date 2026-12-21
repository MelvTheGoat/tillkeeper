"""Run a part of the service: `python -m tillkeeper.service api`."""

import argparse
import asyncio
import base64
import logging
import os
import secrets
import sys
from pathlib import Path

import httpx
import uvicorn
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tillkeeper.contracts import BASE_SEPOLIA, TillkeeperError
from tillkeeper.service.checks import Checks
from tillkeeper.service.config import read_settings
from tillkeeper.service.db import connect, migrate
from tillkeeper.service.login import PersonCaller
from tillkeeper.service.owner import OwnerActions, create_owner
from tillkeeper.service.settle import EvmChain, Settler, SignerClient

log = logging.getLogger("tillkeeper")
SECONDS_BETWEEN_RUNS = 10
PUBLIC_NODE = "https://sepolia.base.org"


def new_keys(folder: Path) -> None:
    """Make every key a new installation needs. Existing keys are never replaced.

    Only the owner of the folder can open it. The files inside can be read, so that a container
    that runs as another user can use them.
    """
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    made = {
        "token.key": base64.b64encode(key.private_bytes_raw()).decode(),
        "token.pub": base64.b64encode(key.public_key().public_bytes_raw()).decode(),
        "wallet.key": "0x" + secrets.token_hex(32),
    }
    if any((folder / name).exists() for name in made):
        print("Keys already exist. Nothing was changed.")
        return
    for name, text in made.items():
        (folder / name).write_text(text + "\n")
    print(f"New keys are in {folder}. The wallet is for test money only.")


async def work() -> None:
    """Settle old payments and close late holds, again and again."""
    settings = read_settings()
    pool = await connect(settings.database_url, size=4)
    await migrate(pool)
    nodes = {BASE_SEPOLIA: os.environ.get("TILLKEEPER_BASE_SEPOLIA_NODE", PUBLIC_NODE)}
    if extra := os.environ.get("TILLKEEPER_LOCAL_CHAIN_NODE"):
        nodes["eip155:31337"] = extra
    async with httpx.AsyncClient(timeout=10) as http:
        signer = None
        if settings.signer_url and settings.signer_secret:
            signer = SignerClient(http, settings.signer_url, settings.signer_secret)
        settler = Settler(pool, signer, EvmChain(http, nodes))
        checks = Checks(pool, settings.token_key)
        while True:
            try:
                settled, closed = await settler.run_once(), await checks.close_late_holds()
                if settled or closed:
                    log.info("settled %d payments, closed %d late holds", settled, closed)
            except Exception:
                log.exception("this run failed, trying again soon")
            await asyncio.sleep(SECONDS_BETWEEN_RUNS)


async def add_owner(owner: str, name: str, policy: str) -> None:
    """Create an owner. The password comes from standard input, so it is never in a command."""
    password = sys.stdin.readline().rstrip("\n")
    text = sys.stdin.read() if policy == "-" else Path(policy).read_text(encoding="utf-8")
    pool = await connect(read_settings().database_url, size=1)
    await migrate(pool)
    await create_owner(pool, owner, name, password, text)
    await pool.close()


async def add_key(owner: str, name: str, agent: str) -> None:
    """Make a key for an agent and print it. This is the only time that it is shown."""
    pool = await connect(read_settings().database_url, size=1)
    try:
        _, key = await OwnerActions(pool).make_key(PersonCaller("", owner, name), agent)
    except TillkeeperError as error:
        sys.exit(f"No key was made: {error.response().error.message}")
    finally:
        await pool.close()
    print(key)


def main() -> None:
    """Read the command and run it."""
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(levelname)s %(message)s")
    logging.getLogger("httpx").setLevel(logging.WARNING)
    parser = argparse.ArgumentParser(prog="python -m tillkeeper.service")
    commands = parser.add_subparsers(dest="command", required=True)
    api = commands.add_parser("api", help="run the API")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8400)
    api.add_argument("--workers", type=int, default=1)
    commands.add_parser("worker", help="settle payments and close late holds")
    keys = commands.add_parser("new-keys", help="make the keys for a new installation")
    keys.add_argument("folder", type=Path)
    owner = commands.add_parser("create-owner", help="add an owner, with the password on stdin")
    owner.add_argument("owner")
    owner.add_argument("name")
    owner.add_argument("policy", help="a file, or - to read it after the password")
    key = commands.add_parser("create-key", help="make a key for an agent and print it")
    key.add_argument("owner")
    key.add_argument("name", help="the person who asks for it, for the log")
    key.add_argument("agent")
    args = parser.parse_args()
    if args.command == "api":
        uvicorn.run(
            "tillkeeper.service.api:make_app",
            factory=True,
            host=args.host,
            port=args.port,
            workers=args.workers,
            access_log=False,
        )
    elif args.command == "worker":
        asyncio.run(work())
    elif args.command == "new-keys":
        new_keys(args.folder)
    elif args.command == "create-key":
        asyncio.run(add_key(args.owner, args.name, args.agent))
    else:
        asyncio.run(add_owner(args.owner, args.name, args.policy))


if __name__ == "__main__":
    main()
