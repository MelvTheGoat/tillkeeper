"""The trust score: hard to fake, and only complaints lower it."""

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tillkeeper.risk.trust import FEWEST_OWNERS, PublicFacts, cost_to_fake, trust_in

NOTHING = trust_in(None).score
facts = st.builds(
    PublicFacts,
    age_days=st.floats(0, 5000),
    buyers=st.integers(0, 10**6),
    careful_buyers=st.floats(0, 10**6),
    same_price_share=st.floats(0, 1),
)


def test_a_payee_without_a_past_gets_a_low_average() -> None:
    assert NOTHING == 33
    assert trust_in(None).because == ("We know nothing about it yet.",)


def test_a_thousand_fake_wallets_change_nothing() -> None:
    fake = PublicFacts(age_days=300, buyers=1000, careful_buyers=0.0, same_price_share=1.0)
    assert trust_in(fake).score == NOTHING


def test_buyers_with_a_past_raise_the_score() -> None:
    def score(careful: float, age: float = 60) -> int:
        return trust_in(PublicFacts(age, 50, careful, 1.0)).score

    assert NOTHING < score(1) < score(5) < score(40) < 100
    assert score(10, age=1) < score(10, age=30)


def test_other_owners_stay_hidden_while_they_are_few() -> None:
    few = trust_in(None, other_owners=FEWEST_OWNERS - 1)
    assert few == trust_in(None)
    many = trust_in(None, other_owners=FEWEST_OWNERS)
    assert many.score > NOTHING
    assert many.because == ("5 other owners pay it.",)


@given(facts, st.integers(0, 1000), st.integers(0, 50))
def test_a_complaint_never_helps(found: PublicFacts, owners: int, complaints: int) -> None:
    before = trust_in(found, other_owners=owners, complaints=complaints)
    after = trust_in(found, other_owners=owners, complaints=complaints + 1)
    assert 0 <= after.score <= before.score <= 100


def test_the_price_of_a_fake_score() -> None:
    assert cost_to_fake(NOTHING) == 0
    assert cost_to_fake(50) < cost_to_fake(80) < cost_to_fake(95)
    for score in (50, 80, 95):
        careful = cost_to_fake(score)
        best = PublicFacts(1000, 10**6, careful, 1.0)
        assert trust_in(best).score == pytest.approx(score, abs=1)
    with pytest.raises(ValueError, match="nobody"):
        cost_to_fake(100)
