"""The demo parts that can be tested without a chain."""

import json
from pathlib import Path

import httpx
import pytest
from tillkeeper_demo.chain import USDC, balance, give_usdc, is_local

GENESIS = json.loads((Path(__file__).parents[1] / "genesis.json").read_text())


def test_the_local_chain_starts_with_the_contract_and_no_money() -> None:
    assert GENESIS["config"]["chainId"] == 84532
    contracts = GENESIS["alloc"]
    assert USDC in contracts
    assert len(contracts) == 3, "the proxy, its code and the helper for signatures"
    assert all(contract["code"] != "0x" for contract in contracts.values())
    assert all(contract["balance"] == "0x0" for contract in contracts.values())


def test_money_is_written_where_the_contract_keeps_balances() -> None:
    seen = []

    def node(request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        seen.append((body["method"], *body["params"]))
        return httpx.Response(200, json={"result": "0x64"})

    wallet = "0x" + "00" * 19 + "01"
    with httpx.Client(transport=httpx.MockTransport(node)) as http:
        give_usdc(http, "http://node", wallet, 100)
        assert balance(http, "http://node", wallet) == 100
    # keccak256 of the wallet and slot 9, each written as 32 bytes.
    place = "0x92e85d02570a8092d09a6e3a57665bc3815a2699a4074001bf1ccabf660f5a36"
    assert seen[0] == ("anvil_setStorageAt", USDC, place, "0x" + "0" * 62 + "64")


@pytest.mark.parametrize(("name", "local"), [("anvil/v1.5.1", True), ("op-reth/v1", False)])
def test_made_up_money_is_only_for_our_own_chain(name: str, local: bool) -> None:
    transport = httpx.MockTransport(lambda _: httpx.Response(200, json={"result": name}))
    with httpx.Client(transport=transport) as http:
        assert is_local(http, "http://node") is local
