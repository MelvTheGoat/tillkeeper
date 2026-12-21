"""Make the keys for the demo: `python -m tillkeeper_demo.keys .local`. For test money only."""

import sys
from pathlib import Path

from eth_account import Account


def main() -> None:
    """Make the keys that are missing. Existing ones are never replaced."""
    folder = Path(sys.argv[1])
    for name in ("facilitator", "shop"):
        file = folder / f"{name}.key"
        if not file.exists():
            account = Account.create()
            file.write_text(f"0x{bytes(account.key).hex()}\n")
            (folder / f"{name}.address").write_text(f"{account.address}\n")


if __name__ == "__main__":
    main()
