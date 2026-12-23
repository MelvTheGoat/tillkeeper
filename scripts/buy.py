"""A scripted buyer that pays the demo shop through Tillkeeper, started by `make demo`.

The payments are real x402 payments, signed by our signer and settled by the test USDC contract, on
a test chain that runs on your machine. Every line must say "ok".
"""

import argparse
import asyncio
import os
import subprocess
import sys
import tempfile
import time
from collections import Counter
from pathlib import Path

import httpx
from eth_account import Account
from mcp import Client
from mcp_types import TextContent
from stack import CORE, SIGNER, Headers, new_key, new_owner
from tillkeeper_client import CannotPay, PaymentBlocked, PaymentHeld, Tillkeeper
from tillkeeper_demo.chain import USDC, balance, give_usdc, is_local
from x402 import x402Client
from x402.http.clients.httpx import x402AsyncTransport
from x402.http.utils import decode_payment_response_header
from x402.mechanisms.evm import EthAccountSigner
from x402.mechanisms.evm.exact import register_exact_evm_client

SHOP = "http://127.0.0.1:8500"
NODE = "http://127.0.0.1:8545"
PUBLIC_NODE = "https://sepolia.base.org"
PUBLIC_RECORD = "https://sepolia.basescan.org/tx/"
GATEWAY = "http://127.0.0.1:8402"
POLICY = """
version = 1
currency = "USD"
limits = { per_payment = "1.00", windows = [{ hours = 1, amount = "2.00" }] }
approval = { above = "0.50" }
assets = [{ network = "eip155:84532", asset = "0x036CbD53842c5426634e7929541eC2318f3dCF7e" }]
"""
WHEN_DOWN = """
payees = { allowed = ["SHOP"] }
when_down = { allow_known_payees = true, per_payment = "0.05", total = "0.051" }
"""
failures: list[str] = []


def expect(what: str, found: object, wanted: object) -> None:
    """Print one result."""
    good = found == wanted
    print(f"{'ok  ' if good else 'FAIL'} {what}" + ("" if good else f": {found!r}, not {wanted!r}"))
    if not good:
        failures.append(what)


async def try_to_buy(
    http: httpx.AsyncClient, product: str, transactions: list[str] | None = None
) -> str:
    """Buy one product. Returns "bought" or the reason why not. Adds the payment's public ID."""
    try:
        reply = await http.get(f"{SHOP}/{product}")
    except PaymentHeld:
        return "held"
    except PaymentBlocked:
        return "blocked"
    except CannotPay as error:
        return str(error.code or error)
    if reply.status_code != 200:
        return f"status {reply.status_code}"
    if transactions is not None:
        paid = decode_payment_response_header(reply.headers["PAYMENT-RESPONSE"])
        transactions.append(paid.transaction)
    return "bought"


async def buy_things(key: str, person: Headers) -> None:
    """Buy cheap things, wait for a yes for a dear one, and run into the limits."""
    async with (
        Tillkeeper(CORE, key, SIGNER) as keeper,
        keeper.httpx() as http,
        httpx.AsyncClient() as plain,
    ):
        unpaid = await plain.get(f"{SHOP}/report")
        expect("without paying, the shop says 402", unpaid.status_code, 402)
        with keeper.about(task="Find out about the weather and the market"):
            for product in ("weather", "report", "photo"):
                expect(f"buy: {product}", await try_to_buy(http, product), "bought")
            expect("25 dollars is over the limit", await try_to_buy(http, "archive"), "blocked")
            expect("80 cents needs a person", await try_to_buy(http, "dataset"), "held")
        holds = (await plain.get(f"{CORE}/v1/holds", headers=person)).json()
        expect("the person sees one held payment", len(holds), 1)
        path = f"{CORE}/v1/holds/{holds[0]['decision']['decision_id']}/answer"
        (await plain.post(path, json={"approve": True}, headers=person)).raise_for_status()
        with keeper.about(task="Find out about the weather and the market"):
            again = await try_to_buy(http, "dataset")
            expect("after a yes, the same request pays", again, "bought")
        # 1.051 of 2.00 dollars are gone, so 18 more reports at 0.05 fit, and no more.
        results = await asyncio.gather(*(try_to_buy(http, "report") for _ in range(30)))
        expect("30 orders at once: 18 fit the budget", results.count("bought"), 18)
        expect("the other 12 are blocked", Counter(results), {"bought": 18, "blocked": 12})


def compose(*words: str) -> None:
    """Give an order to Docker."""
    subprocess.run(["docker", "compose", *words], capture_output=True, check=True)  # noqa: S603, S607


def buy_while_tillkeeper_is_down(shop_wallet: str) -> None:
    """Stop the service, and pay a known shop from the allowance that the owner set."""
    owner, person = new_owner(POLICY + WHEN_DOWN.replace("SHOP", shop_wallet))
    key = new_key(person, "shopping-bot")["Authorization"].removeprefix("Bearer ")

    async def buy() -> None:
        async with Tillkeeper(CORE, key, SIGNER) as keeper, keeper.httpx() as http:
            expect("before: buy the weather", await try_to_buy(http, "weather"), "bought")
            await asyncio.to_thread(compose, "stop", "api")
            for product, amount, wanted in (
                ("report", "5 cents fit the allowance", "bought"),
                ("dataset", "80 cents do not", "not_in_allowance"),
                ("weather", "a tenth of a cent still fits", "bought"),
                ("weather", "then nothing is left of it", "allowance_used_up"),
            ):
                expect(f"Tillkeeper is down: {amount}", await try_to_buy(http, product), wanted)

    try:
        asyncio.run(buy())
    finally:
        compose("start", "api")
    end, wanted = time.monotonic() + 60, "held|0.052"
    while (found := money_by_state(owner)) != wanted and time.monotonic() < end:
        time.sleep(1)
    expect("all three payments count in the budget", found, wanted)


async def use_a_paid_tool() -> str:
    """Call a paid MCP tool with a plain MCP client that knows nothing about payments."""
    async with Client(f"{GATEWAY}/tools") as client:
        result = await client.call_tool("tide_table", {})
    [content] = result.content
    return content.text if isinstance(content, TextContent) and not result.is_error else "refused"


def buy_through_the_gateway(settings: dict[str, str]) -> None:
    """Buy with programs that know nothing about payments."""
    with tempfile.NamedTemporaryFile("w", suffix=".toml") as file:
        file.write(f'[sellers]\nshop = "{SHOP}"\ntools = "{SHOP}/mcp"\n')
        file.flush()
        command = [sys.executable, "-m", "tillkeeper_client.gateway"]
        gateway = subprocess.Popen(  # noqa: S603 - every word is ours
            command,
            env=os.environ | settings | {"TILLKEEPER_GATEWAY_FILE": file.name},
            stderr=subprocess.DEVNULL,
        )
        try:
            with httpx.Client(transport=httpx.HTTPTransport(retries=8), timeout=30) as http:
                bought = http.get(f"{GATEWAY}/shop/weather")
                expect("gateway: buy the weather", bought.json().get("product"), "weather")
                refused = http.get(f"{GATEWAY}/shop/archive")
                expect("gateway: 25 dollars is over the limit", refused.status_code, 403)
                tides = asyncio.run(use_a_paid_tool())
                expect("gateway: use a paid MCP tool", "High water" in tides, True)
        finally:
            gateway.terminate()
            gateway.wait(10)


def buy_with_typescript(settings: dict[str, str]) -> None:
    """Buy with the TypeScript client."""

    def buy(product: str) -> str:
        command = ["node", "examples/buy.ts", f"{SHOP}/{product}"]
        done = subprocess.run(  # noqa: S603 - every word is ours
            command,
            cwd="clients/typescript",
            env=os.environ | settings,
            capture_output=True,
            text=True,
            check=True,
        )
        return done.stdout

    expect("TypeScript: buy the weather", "Sunny" in buy("weather"), True)
    expect("TypeScript: 25 dollars is over the limit", buy("archive").startswith("block"), True)


async def buy_a_check() -> None:
    """Pay for one check with a new wallet, without any account."""
    account = Account.create()
    wallet = x402Client()
    register_exact_evm_client(wallet, EthAccountSigner(account))
    order = {"payee": "0x" + "ab" * 20, "network": "eip155:84532", "asset": USDC, "amount": "5000"}
    sent: list[str] = []

    async def remember(request: httpx.Request) -> None:
        sent.append(request.headers.get("PAYMENT-SIGNATURE", ""))

    async with (
        httpx.AsyncClient(event_hooks={"request": [remember]}) as inner,
        httpx.AsyncClient(transport=x402AsyncTransport(wallet, Through(inner)), timeout=30) as http,
        httpx.AsyncClient(timeout=30) as plain,
    ):
        address = f"{CORE}/v1/paid-checks"
        poor = await http.post(address, json=order)
        expect("no account: an empty wallet gets no answer", poor.status_code, 402)
        with httpx.Client(timeout=10) as node:
            give_usdc(node, NODE, account.address, 1_500)
            reply = await http.post(address, json=order)
            expect("no account: buy one check", reply.json().get("decision"), "allow")
            left = balance(node, NODE, account.address)
            expect("no account: it cost a tenth of a cent", 1_500 - left, 1_000)
            again = await plain.post(address, json=order, headers={"PAYMENT-SIGNATURE": sent[-1]})
            expect("no account: the same payment works once", again.status_code, 402)


class Through(httpx.AsyncBaseTransport):
    """Send requests with another client, so that we can see them."""

    def __init__(self, http: httpx.AsyncClient) -> None:
        self._http = http

    async def handle_async_request(self, request: httpx.Request) -> httpx.Response:
        """Send one request."""
        return await self._http.send(request)


def ask_on_the_command_line(settings: dict[str, str]) -> None:
    """Ask for a check with the command line tool, without paying."""
    order = ["--payee", "0x" + "ab" * 20, "--network", "eip155:84532", "--asset", USDC]
    for amount, wanted in (("1000", 0), ("600000", 10), ("25000000", 20)):
        command = ["tillkeeper", "check", "--dry-run", *order, "--amount", amount]
        done = subprocess.run(command, env=os.environ | settings, capture_output=True, check=False)  # noqa: S603
        expect(f"command line: exit code {wanted} for {amount}", done.returncode, wanted)


def money_by_state(owner: str) -> str:
    """Read from the database what became of the money."""
    query = (
        "SELECT state, sum(amount)::numeric(9,3) FROM ledger"  # noqa: S608 - our own name
        f" WHERE owner = '{owner}' GROUP BY 1 ORDER BY 1"
    )
    database = ["docker", "compose", "exec", "-T", "postgres", "psql", "-U", "postgres", "-Atc"]
    answer = subprocess.run([*database, query], capture_output=True, text=True, check=True)  # noqa: S603
    return answer.stdout.strip()


def buy_on_the_test_network(key: str, wallet: str) -> None:
    """Buy two cheap things on Base Sepolia, and try a dear one.

    The wallet needs free test USDC first. Anybody can look up the payments afterwards.
    """
    transactions: list[str] = []

    async def buy() -> None:
        async with Tillkeeper(CORE, key, SIGNER) as keeper, keeper.httpx() as http:
            for product in ("weather", "report"):
                found = await try_to_buy(http, product, transactions)
                expect(f"test network: buy {product}", found, "bought")
            stopped = await try_to_buy(http, "archive", transactions)
            expect("test network: 25 dollars is over the limit", stopped, "blocked")

    with httpx.Client(timeout=20) as node:
        before = balance(node, PUBLIC_NODE, wallet)
        if before < 51_000:
            sys.exit(
                f"The test wallet {wallet} has {before / 1_000_000} test USDC and needs 0.051.\n"
                "Get some for free at https://faucet.circle.com (choose USDC and Base Sepolia)."
            )
        asyncio.run(buy())
        end = time.monotonic() + 60
        while (paid := before - balance(node, PUBLIC_NODE, wallet)) < 51_000:
            if time.monotonic() > end:
                break
            time.sleep(2)
    expect("test network: the wallet paid exactly 0.051 USDC", paid, 51_000)
    for transaction in transactions:
        print(f"     public record: {PUBLIC_RECORD}{transaction}")


def buy_on_the_local_chain(key: str, person: Headers, wallet: str) -> None:
    """Run the whole story with made-up money, and compare it with the chain."""
    shop_wallet = Path(".local/shop.address").read_text().strip()
    with httpx.Client(timeout=10) as node:
        if not is_local(node, NODE):
            sys.exit("This script hands out made-up money. It runs only on the local test chain.")
        give_usdc(node, NODE, wallet, 100_000_000)
        shop_before = balance(node, NODE, shop_wallet)
        settings = {
            "TILLKEEPER_URL": CORE,
            "TILLKEEPER_KEY": key,
            "TILLKEEPER_SIGNER_URL": SIGNER,
        }
        ask_on_the_command_line(settings)
        asyncio.run(buy_things(key, person))
        buy_through_the_gateway(settings)
        buy_with_typescript(settings)
        asyncio.run(buy_a_check())
        buy_while_tillkeeper_is_down(shop_wallet)
        paid = 100_000_000 - balance(node, NODE, wallet)
        got = balance(node, NODE, shop_wallet) - shop_before
    expect("the wallet paid exactly 2.007 USDC", paid, 2_007_000)
    expect("the shop got that, and 0.001 for the check", got, paid + 1_000)


def wait_for_the_worker(owner: str) -> None:
    """Wait until the worker has found the payments on the chain.

    The 80 cents that a person approved take 5 minutes more, as that token lives longer.
    """
    print("     waiting up to 4 minutes for the worker to look at the chain")
    end, wanted = time.monotonic() + 240, "held|0.800\nspent|1.155"
    while (found := money_by_state(owner)) != wanted and time.monotonic() < end:
        time.sleep(5)
    expect("the worker found the payments on the chain", found, wanted)


def main() -> None:
    """Read the options and run."""
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--wait", action="store_true", help="wait until the payments are settled")
    parser.add_argument("--testnet", action="store_true", help="buy on the real test network")
    options = parser.parse_args()
    owner, person = new_owner(POLICY)
    key = new_key(person, "shopping-bot")["Authorization"].removeprefix("Bearer ")
    wallet = httpx.get(f"{SIGNER}/health").json()["address"]
    if options.testnet:
        buy_on_the_test_network(key, wallet)
    else:
        buy_on_the_local_chain(key, person, wallet)
        if options.wait:
            wait_for_the_worker(owner)
    if failures:
        sys.exit(f"{len(failures)} failed")


if __name__ == "__main__":
    main()
