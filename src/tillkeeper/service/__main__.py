"""Run a part of the service: `python -m tillkeeper.service api`."""

import argparse
import asyncio
import base64
import logging
import secrets
import sys
from collections.abc import AsyncIterator, Coroutine
from contextlib import asynccontextmanager
from pathlib import Path

import httpx
import uvicorn
from asyncpg import PostgresError
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tillkeeper.contracts import TillkeeperError
from tillkeeper.quiet_log import SETUP, keep_quiet
from tillkeeper.risk.model import load_model
from tillkeeper.service.accounts import (
    add_person,
    check_name,
    create_owner,
    remove_owner,
    remove_person,
    set_password,
)
from tillkeeper.service.allowance import keep_collecting
from tillkeeper.service.checks import Checks
from tillkeeper.service.config import Settings, read_settings
from tillkeeper.service.db import Pool, connect, let_use, migrate
from tillkeeper.service.forecast_checks import keep_comparing
from tillkeeper.service.login import PersonCaller
from tillkeeper.service.metrics import ran, serve, share_between_processes
from tillkeeper.service.models import (
    NotReady,
    keep_current,
    keep_scoring,
    list_models,
    promote,
    roll_back,
)
from tillkeeper.service.owner import OwnerActions
from tillkeeper.service.payees import load_facts
from tillkeeper.service.refunds import keep_checking
from tillkeeper.service.reviews import keep_picking
from tillkeeper.service.sanctions import keep_fresh
from tillkeeper.service.settle import EvmChain, Signers, make_settler
from tillkeeper.service.state import keep_looking
from tillkeeper.service.watch import keep_watching
from tillkeeper.service.webhooks import Webhooks

log = logging.getLogger("tillkeeper")
SECONDS_BETWEEN_RUNS = 10


def new_keys(folder: Path) -> None:
    """Make every key that an installation needs and does not have. None is ever replaced.

    Only the owner of the folder can open it. The files inside can be read, so that a container
    that runs as another user can use them.
    """
    folder.mkdir(mode=0o700, parents=True, exist_ok=True)
    key = Ed25519PrivateKey.generate()
    sets = (
        {
            "token.key": base64.b64encode(key.private_bytes_raw()).decode(),
            "token.pub": base64.b64encode(key.public_key().public_bytes_raw()).decode(),
        },
        {"wallet.key": "0x" + secrets.token_hex(32)},
        {"webhook.key": base64.b64encode(secrets.token_bytes(32)).decode()},
    )
    made = [one for one in sets if not any((folder / name).exists() for name in one)]
    for name, text in ((name, text) for one in made for name, text in one.items()):
        (folder / name).write_text(text + "\n")
    names = [name for one in made for name in one]
    if not names:
        print("Keys already exist. Nothing was changed.")
        return
    print(f"New keys are in {folder}: {', '.join(names)}. The wallet is for test money only.")


async def work() -> None:
    """Settle payments, close late holds, warn owners and send webhooks."""
    settings = read_settings()
    pool = await connect(settings.database_url, size=4)
    await migrate(pool)
    checks = Checks(
        pool, settings.token_key, load_model(), sanctions_within=settings.sanctions_within
    )
    if settings.metrics_port:
        serve(settings.metrics_port)
    async with asyncio.TaskGroup() as jobs:
        jobs.create_task(keep_looking(pool, settings))
        jobs.create_task(keep_comparing(pool))
        jobs.create_task(keep_current(pool, checks.use))
        jobs.create_task(keep_scoring(pool))
        jobs.create_task(settle_and_close(settings, pool, checks))
        jobs.create_task(ask_the_signer(settings, pool))
        jobs.create_task(keep_fresh(pool))
        jobs.create_task(keep_watching(pool))
        jobs.create_task(keep_picking(pool))
        hooks = Webhooks(pool, settings.webhook_key, private=settings.private_webhooks)
        jobs.create_task(hooks.keep_sending())


async def settle_and_close(settings: Settings, pool: Pool, checks: Checks) -> None:
    """Settle old payments and close late holds, again and again."""
    async with httpx.AsyncClient(timeout=10) as http:
        settler = make_settler(pool, http, settings)
        while True:
            try:
                settled, closed = await settler.run_once(), await checks.close_late_holds()
                if settled or closed:
                    log.info("settled %d payments, closed %d late holds", settled, closed)
                ran("settle")
            except Exception:
                log.exception("this run failed, trying again soon")
            await asyncio.sleep(SECONDS_BETWEEN_RUNS)


async def ask_the_signer(settings: Settings, pool: Pool) -> None:
    """Record payments that were made from an allowance, and look for refunds."""
    async with httpx.AsyncClient(timeout=10) as http:
        signers = Signers(http, settings)
        async with asyncio.TaskGroup() as jobs:
            learn = load_model() is not None
            for signer in signers:
                jobs.create_task(keep_collecting(pool, signer, learn=learn))
            jobs.create_task(keep_checking(pool, signers, EvmChain(http, settings.nodes)))


async def change_accounts(args: argparse.Namespace) -> None:
    """Add or remove owners and people. A password comes from standard input, never in a command."""
    owner, name = args.owner, getattr(args, "name", "")
    if args.command == "remove-owner" and not args.yes:
        sys.exit(
            f"This removes {owner} for good: people, keys, policies, payments and the log."
            " Add --yes to do it."
        )
    password = "" if args.command.startswith("remove") else sys.stdin.readline().rstrip("\n")
    async with database() as pool:
        if args.command == "create-owner":
            text = sys.stdin.read() if args.policy == "-" else Path(args.policy).read_text("utf-8")
            await create_owner(pool, owner, name, password, text)
            print(f"{name} can now log in for the new owner {owner}.")
        elif args.command == "add-person":
            await add_person(pool, owner, name, password)
            print(f"{name} can now log in for {owner}.")
        elif args.command == "set-password":
            await set_password(pool, owner, name, password)
            print(f"{name} has a new password, and is logged out everywhere.")
        elif args.command == "remove-person":
            await remove_person(pool, owner, name)
            print(f"{name} can no longer log in for {owner}. Keys of agents still work.")
        else:
            await remove_owner(pool, owner)
            print(f"Everything about {owner} is removed.")


async def prepare(user: str | None) -> None:
    """Bring the tables up to date, and let a database user use them."""
    async with database() as pool:
        if user:
            await let_use(pool, user)
    print("The tables are up to date.")


async def add_key(owner: str, name: str, agent: str) -> None:
    """Make a key for an agent and print it. This is the only time that it is shown."""
    check_name("agent", agent)
    async with database() as pool:
        try:
            _, key = await OwnerActions(pool).make_key(PersonCaller("", owner, name), agent)
        except TillkeeperError as error:
            sys.exit(f"Nothing was changed.\nowner: {error.response().error.message}")
    print(key)


async def load_payees(path: Path) -> None:
    """Load what the public blockchain shows about payees."""
    async with database() as pool, pool.acquire() as connection:
        count = await load_facts(connection, path)
    print(f"Loaded facts about {count} payees.")


@asynccontextmanager
async def database() -> AsyncIterator[Pool]:
    """Open the database for one command, with tables that are up to date."""
    pool = await connect(read_settings().database_url, size=1)
    try:
        await migrate(pool)
        yield pool
    finally:
        await pool.close()


async def change_model(args: argparse.Namespace) -> None:
    """List the risk models, let a new one take over, or go back to the one before."""
    async with database() as pool:
        if args.command == "promote":
            for gate in await promote(pool, args.version, f"person:{args.name}"):
                print(f"passed: {gate.name}. {gate.says}")
        elif args.command == "roll-back":
            print(f"The live risk model is {await roll_back(pool, f'person:{args.name}')} again.")
        else:
            async with pool.acquire() as connection:
                for entry in await list_models(connection):
                    print(f"{'live' if entry.live else '    '}  {entry.version:20} {entry.state}")


def once(work: Coroutine[None, None, None]) -> None:
    """Run one command to its end. If it cannot work, say why in words and not with a traceback."""
    try:
        asyncio.run(work)
    except TillkeeperError as error:
        about = error.response().error
        sys.exit("Nothing was changed.\n" + "\n".join(about.fields or (about.message,)))
    except NotReady as error:
        sys.exit(f"Nothing was changed.\n{error}")
    except PostgresError as error:
        sys.exit(f"Nothing was changed. The database says: {error}")
    except FileNotFoundError as error:
        sys.exit(f"Nothing was changed. There is no file {error.filename}")
    except OSError as error:
        sys.exit(f"Nothing was changed. {error}")


def main() -> None:
    """Read the command and run it."""
    keep_quiet()
    parser = argparse.ArgumentParser(prog="python -m tillkeeper.service")
    commands = parser.add_subparsers(dest="command", required=True)
    api = commands.add_parser("api", help="run the API")
    api.add_argument("--host", default="127.0.0.1")
    api.add_argument("--port", type=int, default=8400)
    api.add_argument("--workers", type=int, default=1)
    commands.add_parser("worker", help="settle payments, close late holds, warn owners")
    tables = commands.add_parser("migrate", help="bring the tables up to date")
    tables.add_argument("--app-user", help="the database user of the service, with few rights")
    keys = commands.add_parser("new-keys", help="make the keys for a new installation")
    keys.add_argument("folder", type=Path)
    owner = commands.add_parser("create-owner", help="add an owner, with the password on stdin")
    owner.add_argument("owner")
    owner.add_argument("name")
    owner.add_argument("policy", help="a file, or - to read it after the password")
    for command, does in (
        ("add-person", "let one more person log in for an owner, with the password on stdin"),
        ("set-password", "give a person the password on stdin, and end their sessions"),
        ("remove-person", "let a person no longer log in"),
    ):
        person = commands.add_parser(command, help=does)
        person.add_argument("owner")
        person.add_argument("name")
    gone = commands.add_parser("remove-owner", help="remove everything about an owner, for good")
    gone.add_argument("owner")
    gone.add_argument("--yes", action="store_true", help="do it")
    key = commands.add_parser("create-key", help="make a key for an agent and print it")
    key.add_argument("owner")
    key.add_argument("name", help="the person who asks for it, for the log")
    key.add_argument("agent")
    payees = commands.add_parser("load-payees", help="load public facts about payees from a file")
    payees.add_argument("file", type=Path)
    commands.add_parser("models", help="list the risk models")
    new = commands.add_parser("promote", help="let a silent risk model take over")
    new.add_argument("version")
    new.add_argument("name", help="the person who asks for it, for the log")
    old = commands.add_parser("roll-back", help="bring back the risk model from before")
    old.add_argument("name", help="the person who asks for it, for the log")
    args = parser.parse_args()
    if args.command == "api":
        if port := read_settings().metrics_port:
            if args.workers > 1:
                share_between_processes()
            serve(port)
        uvicorn.run(
            "tillkeeper.service.api:make_app",
            factory=True,
            host=args.host,
            port=args.port,
            workers=args.workers,
            access_log=False,
            server_header=False,
            log_config=SETUP,
            # A process needs some seconds to start. On a busy machine, 5 are not enough.
            timeout_worker_healthcheck=60,
        )
    elif args.command == "worker":
        try:
            asyncio.run(work())
        except Exception:
            log.exception("the worker stopped")
            sys.exit(1)
    elif args.command == "migrate":
        once(prepare(args.app_user))
    elif args.command == "new-keys":
        new_keys(args.folder)
    elif args.command == "create-key":
        once(add_key(args.owner, args.name, args.agent))
    elif args.command in ("models", "promote", "roll-back"):
        once(change_model(args))
    elif args.command == "load-payees":
        once(load_payees(args.file))
    else:
        once(change_accounts(args))


if __name__ == "__main__":
    main()
