"""The policy file."""

from decimal import Decimal
from pathlib import Path

import pytest

from tillkeeper.contracts import Policy, PolicyError, load_policy, read_policy

ROOT = Path(__file__).parent.parent
SMALL = """
version = 1
currency = "USD"
limits = { windows = [{ hours = 24, amount = "10.00" }] }
assets = [{ network = "card", asset = "USD" }]
"""


def test_the_example_file_works() -> None:
    policy = load_policy(ROOT / "examples/policy.toml")
    assert policy.limits.per_payment == Decimal("1.00")
    assert [w.hours for w in policy.limits.windows] == [1, 24, 720]
    assert policy.payees.blocked == {"0x000000000000000000000000000000000000dead"}
    assert policy.family("search-helper") == ("search-helper", "research-bot")
    assert policy.family("unlisted-bot") == ("unlisted-bot",)


def test_the_safe_choice_is_the_default() -> None:
    policy = read_policy(SMALL)
    assert not policy.when_down.allow_known_payees
    assert policy.approval.answer_within_minutes == 60


@pytest.mark.parametrize(
    ("change", "message"),
    [
        ("version = 1", "version = 2"),
        ('"10.00"', "10.00"),
        ('"10.00"', '"0"'),
        ('"10.00"', '"-1"'),
        ("hours = 24", "hours = 0"),
        ('[{ hours = 24, amount = "10.00" }]', "[]"),
        ('asset = "USD"', 'asset = "EUR"'),
        ('asset = "USD"', 'asset = "XYZ"'),
        ('currency = "USD"', 'currency = "usd"'),
        ('currency = "USD"', 'currency = "USD"\nlimit = 5'),
        ('currency = "USD"', "currency = "),
    ],
)
def test_wrong_policies_are_refused(change: str, message: str) -> None:
    assert change in SMALL
    with pytest.raises(PolicyError):
        read_policy(SMALL.replace(change, message))


@pytest.mark.parametrize(
    ("extra", "message"),
    [
        ("[agents.a]\nparent = 'b'", "no agent is called b"),
        ("[agents.a]\nparent = 'b'\n[agents.b]\nparent = 'a'", "parents of each other"),
        ("[when_down]\nallow_known_payees = true", "set per_payment and total"),
        ("[payees]\nallowed = ['0xAB']\nblocked = ['0xab']", "both allowed and blocked"),
        ("[agents.a.limits]\nwindows = [{hours=1,amount='1'},{hours=1,amount='2'}]", "once"),
    ],
)
def test_errors_say_what_to_fix(extra: str, message: str) -> None:
    with pytest.raises(PolicyError, match=message):
        read_policy(SMALL + extra)


def test_another_currency_works_with_a_rate() -> None:
    text = SMALL.replace('asset = "USD"', 'asset = "EUR"') + '[rates]\nEUR = "1.08"'
    assert isinstance(read_policy(text), Policy)
