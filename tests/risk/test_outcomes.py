"""What a payment turned out to be: people decide, and an agent's word can only make it worse."""

from dataclasses import replace

import pytest
from hypothesis import given
from hypothesis import strategies as st

from tillkeeper.contracts import OutcomeKind
from tillkeeper.risk.outcomes import CameBack, Source, Truth, read_weights, what_it_was

ANYTHING = st.builds(
    CameBack,
    looked_back=st.none() | st.booleans(),
    answered=st.none() | st.booleans(),
    money_came_back=st.booleans(),
    reported=st.none() | st.sampled_from(OutcomeKind),
    paid=st.booleans(),
)


def how_bad(truth: Truth | None) -> float:
    if truth is None:
        return 0
    return -truth.weight if truth.fine else truth.weight


@given(ANYTHING, st.sampled_from(OutcomeKind))
def test_no_report_by_an_agent_makes_a_payment_look_better(
    back: CameBack, report: OutcomeKind
) -> None:
    silent = replace(back, reported=None)
    assert how_bad(what_it_was(replace(back, reported=report))) >= how_bad(what_it_was(silent))


@given(ANYTHING)
def test_only_a_person_can_say_that_a_payment_was_fine(back: CameBack) -> None:
    truth = what_it_was(back)
    if truth is not None and truth.fine:
        assert truth.source in (Source.PERSON_LOOKED_BACK, Source.PERSON_ANSWERED)
        assert True in (back.looked_back, back.answered)


@pytest.mark.parametrize("report", [None, OutcomeKind.DELIVERED])
def test_silence_and_praise_say_nothing(report: OutcomeKind | None) -> None:
    assert what_it_was(CameBack(reported=report, paid=True)) is None


def test_the_person_who_looked_back_has_the_last_word() -> None:
    truth = what_it_was(CameBack(looked_back=True, money_came_back=True, reported="not_delivered"))
    assert truth is not None
    assert truth.fine


def test_a_yes_before_the_payment_does_not_hide_what_went_wrong_after_it() -> None:
    truth = what_it_was(CameBack(answered=True, reported="not_delivered", paid=True))
    assert truth == Truth(False, Source.AGENT_COMPLAINED, 0.3)


def test_a_failed_payment_is_strange_only_if_the_money_left() -> None:
    failed = CameBack(reported="payment_failed")
    assert what_it_was(failed) is None
    truth = what_it_was(replace(failed, paid=True))
    assert truth is not None
    assert (truth.fine, truth.source) == (False, Source.FAILED_BUT_PAID)


def test_a_person_counts_more_than_an_agent() -> None:
    weights = read_weights()
    assert weights[Source.PERSON_LOOKED_BACK] == max(weights.values())
    agent = max(weights[Source.AGENT_COMPLAINED], weights[Source.FAILED_BUT_PAID])
    assert agent < min(weights[Source.PERSON_ANSWERED], weights[Source.MONEY_CAME_BACK])
