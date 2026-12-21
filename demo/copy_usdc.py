"""Copy the test USDC contract from the Base Sepolia test network into `genesis.json`.

The local test chain starts from this file, so payments there are checked by the same contract code
as on the real test network. Only the code and settings are copied, and no balances.

Run it again only if the contract changes: `python demo/copy_usdc.py`.
"""

import json
import urllib.request
from pathlib import Path
from typing import Any

NODE = "https://sepolia.base.org"
USDC = "0x036CbD53842c5426634e7929541eC2318f3dCF7e"
CODE_ADDRESS_SLOT = "0x7050c9e0f4ca769c69bd3a8ef740bc37934f8e2c036e5a723fd8ee048ed3f8c3"
"""USDC is a proxy: a fixed address that hands every call to code at another address, kept here."""
ADMIN_SLOT = "0x10d6a54a4754c8869d6886b5f5d7fbfa5b4522237ea5c60d11bc4e7a1ff9390b"
"""Who may change that address. If this is left empty, calls with no sender fail."""
SETTINGS_SLOTS = 20
TOTAL_SUPPLY_SLOT = 11
OUT = Path(__file__).parent / "genesis.json"


def ask(method: str, *params: object) -> Any:
    """Ask the public node one question."""
    body = {"jsonrpc": "2.0", "id": 1, "method": method, "params": params}
    headers = {"Content-Type": "application/json", "User-Agent": "tillkeeper"}
    request = urllib.request.Request(NODE, json.dumps(body).encode(), headers)
    with urllib.request.urlopen(request, timeout=30) as reply:  # noqa: S310 - a fixed address
        return json.load(reply)["result"]


def helpers(code: str, block: str) -> dict[str, str]:
    """Find the helper contracts that this code calls. Their addresses are written in the code.

    The instruction 0x73 is followed by 20 bytes, which may be an address.
    """
    found = {}
    data = bytes.fromhex(code[2:])
    for place in (n for n, byte in enumerate(data[:-20]) if byte == 0x73):
        address = "0x" + data[place + 1 : place + 21].hex()
        looks_real = address[2:6] != "0000" and address[2:10] != "ffffffff"
        if looks_real and (helper := ask("eth_getCode", address, block)) != "0x":
            found[address] = helper
    return found


def main() -> None:
    """Read the contract and write the file."""
    block = ask("eth_blockNumber")
    code_address = "0x" + ask("eth_getStorageAt", USDC, CODE_ADDRESS_SLOT, block)[-40:]
    slots = [hex(n) for n in range(SETTINGS_SLOTS) if n != TOTAL_SUPPLY_SLOT]
    slots.append(ADMIN_SLOT)
    storage = {slot: ask("eth_getStorageAt", USDC, slot, block) for slot in slots}
    code = ask("eth_getCode", code_address, block)
    storage[CODE_ADDRESS_SLOT] = "0x" + code_address[2:].zfill(64)
    genesis = {
        "config": {"chainId": 84532},
        "difficulty": "0x0",
        "gasLimit": "0x1c9c380",
        "alloc": {
            USDC: {
                "balance": "0x0",
                "code": ask("eth_getCode", USDC, block),
                "storage": {
                    "0x" + slot[2:].zfill(64): value
                    for slot, value in storage.items()
                    if int(value, 16)
                },
            },
            code_address: {"balance": "0x0", "code": code},
            **{a: {"balance": "0x0", "code": c} for a, c in helpers(code, block).items()},
        },
    }
    OUT.write_text(json.dumps(genesis, indent=2) + "\n")
    print(f"Copied the contract as it was at block {int(block, 16)}.")


if __name__ == "__main__":
    main()
