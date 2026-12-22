"""The currencies and tokens Tillkeeper knows.

The number of decimals always comes from this table. A request cannot set it, because a false
number would make a large payment look tiny.
"""

from dataclasses import dataclass
from decimal import Decimal

from tillkeeper.contracts.types import show_money


@dataclass(frozen=True)
class Asset:
    """One currency or token on one network."""

    network: str
    asset: str
    symbol: str
    decimals: int
    currency: str
    """The ordinary currency it stands for."""

    def amount(self, units: int) -> Decimal:
        """Turn the smallest units into a normal amount."""
        return Decimal(units).scaleb(-self.decimals)

    def show(self, units: int) -> str:
        """Write an amount the way a person would, such as "0.0125 USDC" or "0.80 USDC"."""
        whole, _, part = show_money(self.amount(units)).partition(".")
        cents = part.ljust(min(self.decimals, 2), "0")
        return f"{whole}.{cents} {self.symbol}" if cents else f"{whole} {self.symbol}"


BASE_SEPOLIA = "eip155:84532"
BASE_SEPOLIA_USDC = "0x036cbd53842c5426634e7929541ec2318f3dcf7e"

# Decimals for ordinary currencies are from ISO 4217, the standard list of currency codes.
_CENTS = "AUD BRL CAD CHF CZK DKK EUR GBP INR MXN NGN NOK NZD PLN SEK SGD USD ZAR"
_ORDINARY = {**dict.fromkeys(_CENTS.split(), 2), "JPY": 0, "KRW": 0}

ASSETS: tuple[Asset, ...] = (
    Asset(BASE_SEPOLIA, BASE_SEPOLIA_USDC, "USDC", 6, "USD"),
    *(Asset(net, c, c, d, c) for net in ("card", "bank") for c, d in _ORDINARY.items()),
)

_BY_KEY = {(a.network, a.asset): a for a in ASSETS}


def find_asset(network: str, asset: str) -> Asset | None:
    """Return the asset, or nothing if Tillkeeper does not know it."""
    return _BY_KEY.get((network, asset))
