"""Read balances, and hand out made-up money on the local test chain.

The local chain starts from `genesis.json`, which holds a copy of the real test USDC contract. It
has the same network ID as Base Sepolia, but it is a separate chain on your machine.
"""

from typing import Any

import httpx
from eth_utils.crypto import keccak

NETWORK = "eip155:84532"
USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
BALANCES_SLOT = 9
"""Where the USDC contract keeps its balances."""


def ask(http: httpx.Client, node: str, method: str, *params: object) -> Any:
    """Ask a blockchain node one question."""
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    data = http.post(node, json=body).raise_for_status().json()
    if "error" in data:
        raise RuntimeError(f"{method}: {data['error']['message']}")
    return data["result"]


def is_local(http: httpx.Client, node: str) -> bool:
    """Say if this is our own test chain. Only that one lets us hand out money."""
    return "anvil" in str(ask(http, node, "web3_clientVersion")).lower()


def balance(http: httpx.Client, node: str, address: str) -> int:
    """Read a USDC balance, in the smallest unit."""
    call = {"to": USDC, "data": "0x70a08231" + address[2:].lower().zfill(64)}
    return int(ask(http, node, "eth_call", call, "latest"), 16)


def give_usdc(http: httpx.Client, node: str, address: str, units: int) -> None:
    """Set a wallet's balance on the local chain."""
    place = keccak(bytes.fromhex(address[2:].zfill(64)) + BALANCES_SLOT.to_bytes(32, "big"))
    amount = "0x" + units.to_bytes(32, "big").hex()
    ask(http, node, "anvil_setStorageAt", USDC, "0x" + place.hex(), amount)


def give_fee_money(http: httpx.Client, node: str, address: str) -> None:
    """Give a wallet 100 made-up ETH for network fees on the local chain."""
    ask(http, node, "anvil_setBalance", address, hex(100 * 10**18))
