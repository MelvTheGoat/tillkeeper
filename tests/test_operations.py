"""The page for operators must name every setting that the code reads, and no other."""

import re
from pathlib import Path

ROOT = Path(__file__).parent.parent
PAGE = (ROOT / "docs/operations.md").read_text()
CONFIG = (ROOT / "src/tillkeeper/service/config.py").read_text()
SIGNER = (ROOT / "signer/src/tillkeeper_signer/app.py").read_text()


def test_every_setting_of_the_service_is_on_the_page() -> None:
    names = set(re.findall(r"TILLKEEPER_[A-Z_]*[A-Z]\b", CONFIG))
    # These three are put together from two parts.
    names |= {f"TILLKEEPER_PAID_CHECKS_{end}" for end in ("WALLET", "FACILITATOR", "PRICE")}
    assert '("WALLET", "FACILITATOR", "PRICE")' in CONFIG
    assert set(re.findall(r"`(TILLKEEPER_[A-Z_]+)`", PAGE)) == names


def test_every_setting_of_the_signer_is_on_the_page() -> None:
    needed = re.search(r"needed = \[(.*?)\]", SIGNER, re.DOTALL)
    assert needed
    names = {f"SIGNER_{name}" for name in re.findall(r'"([A-Z_]+)"', needed[1])}
    names |= set(re.findall(r"SIGNER_[A-Z_]*[A-Z]\b", SIGNER))
    assert set(re.findall(r"`(SIGNER_[A-Z_]+)`", PAGE)) == names
