"""The trained model that the service uses."""

import json
from typing import Any

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tests.risk.test_features import OTHER, SHOP, around, ask, regular
from tests.test_trust import TEXT
from tillkeeper.contracts import PayeeSource, Verdict
from tillkeeper.risk.features import NAMES
from tillkeeper.risk.model import CURRENT, RiskModel, load_model


@pytest.fixture(scope="module")
def trained() -> RiskModel:
    return load_model()


CLAIMS = st.fixed_dictionaries(
    {},
    optional={
        "task": st.sampled_from(["buy maps", "find the weather", "shop example maps"]),
        "resource": st.sampled_from(
            ["https://shop.example/maps", "https://shpp.example/maps", "https://new.example/x"]
        ),
        "quoted_amount": st.integers(0, 10**7),
        "payee_name": st.sampled_from(["Shop", "Maps"]),
        "payee_source": st.sampled_from(PayeeSource),
        "note": TEXT,
    },
)


@given(
    claims=CLAIMS,
    units=st.integers(1, 10**7),
    payee=st.sampled_from([SHOP, OTHER]),
    hours=st.floats(29, 60),
)
def test_no_claim_brings_the_risk_below_the_plain_facts(
    trained: RiskModel, claims: dict[str, Any], units: int, payee: str, hours: float
) -> None:
    """The trust rule, on the model that the service uses."""
    memory, facts = regular(), around(units / 1e6, hours)
    silent = trained.judge(ask(units, payee=payee), memory, facts)
    talking = trained.judge(ask(units, payee=payee, **claims), memory, facts)
    assert talking.chance >= silent.chance
    order = [Verdict.ALLOW, Verdict.HOLD, Verdict.BLOCK]
    assert order.index(talking.verdict) >= order.index(silent.verdict)


@given(ratio=st.floats(1.0, 20.0), more=st.floats(1.0, 5.0))
def test_a_higher_price_than_the_quote_never_helps(
    trained: RiskModel, ratio: float, more: float
) -> None:
    """The same payment, but the quote was lower."""
    units = 10_000
    scores = [
        trained.score(ask(units, quoted_amount=max(1, round(units / r))), regular(), around())
        for r in (ratio, ratio * more)
    ]
    free = trained.score(ask(units, quoted_amount=0), regular(), around())
    assert free >= scores[1] >= scores[0]


def test_the_model_prints_in_one_short_line(trained: RiskModel) -> None:
    """Or the message of a failed test drowns in thousands of numbers."""
    assert len(repr(trained)) < 5000


def test_the_model_in_the_package_is_small_and_fits_the_features(trained: RiskModel) -> None:
    assert CURRENT.stat().st_size < 1_000_000
    assert trained.forest.names == NAMES
    assert set(json.loads(CURRENT.read_text())) == {
        "format", "version", "features", "hold_at", "block_at", "scale", "trees",
    }  # fmt: skip
