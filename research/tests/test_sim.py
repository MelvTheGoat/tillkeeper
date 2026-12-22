"""The simulator: same seed same payments, attacks that do what they say, and no giveaways."""

import json
from pathlib import Path

import polars as pl
import pytest
from tillkeeper_research.sim import check, honest
from tillkeeper_research.sim.attacks import ATTACKS
from tillkeeper_research.sim.run import Simulation, simulate
from tillkeeper_research.sim.settings import SOURCES, Settings, from_spread, read_settings
from tillkeeper_research.sim.world import DAY, START

from tillkeeper.contracts import PayeeSource, PaymentRequest
from tillkeeper.contracts.assets import BASE_SEPOLIA, BASE_SEPOLIA_USDC

RESULTS = Path(__file__).parents[2] / "results/payments.json"
OVERALL = 0.65
ONE_KIND = 0.9
"""The most that a single field may tell. Splitting is defined by its amounts, so it sets this."""


@pytest.fixture(scope="module")
def settings() -> Settings:
    return read_settings(RESULTS)


@pytest.fixture(scope="module")
def run(settings: Settings) -> Simulation:
    return simulate(1, settings, agents=300, days=60)


def attack(run: Simulation, name: str) -> pl.DataFrame:
    return run.payments.filter(pl.col("attack") == name)


def test_every_number_has_a_source(settings: Settings) -> None:
    assert len(settings.constants) > 40
    for constant in settings.constants.values():
        assert constant.source in SOURCES
        assert constant.why
        assert constant.value is not None


def test_a_spread_is_read_back_at_its_own_points() -> None:
    spread = {"p5": 0.0, "p25": 1.0, "p50": 3.0, "p75": 26.0, "p95": 3604.0}
    for at, value in ((0, 0), (0.05, 0), (0.25, 1), (0.5, 3), (0.75, 26), (0.95, 3604), (1, 3604)):
        assert from_spread(spread, at) == pytest.approx(value)
    assert 3 < from_spread(spread, 0.6) < 26


def test_the_same_seed_gives_the_same_payments(settings: Settings) -> None:
    first, second = (simulate(5, settings, agents=30, days=20) for _ in range(2))
    assert first.payments.equals(second.payments)
    assert first.agents.equals(second.agents)
    assert first.wallets.equals(second.wallets)
    assert not first.payments.equals(simulate(6, settings, agents=30, days=20).payments)


def test_no_single_field_gives_the_answer_away(run: Simulation) -> None:
    found = check.giveaway_table(run.payments)
    assert found.pop("all")[1] < OVERALL
    assert {name: f for name, f in found.items() if f[1] >= ONE_KIND} == {}


def test_the_giveaway_check_finds_a_giveaway(run: Simulation) -> None:
    marked = run.payments.with_columns(
        note=pl.when(pl.col("attack") != "").then(pl.lit("urgent")).otherwise("note")
    )
    assert check.giveaway_table(marked)["all"][1] > 0.9


def test_every_attack_and_hard_case_is_there(run: Simulation) -> None:
    assert {row["attack"] for row in check.attack_table(run.payments)} == set(ATTACKS)
    cases = {row["case"]: row["agents"] for row in check.case_table(run.payments)}
    assert set(cases) == set(honest.HARD_CASES)
    assert min(cases.values()) >= 5


def test_payments_fit_the_real_request(run: Simulation) -> None:
    for row in run.payments.sample(500, seed=3).to_dicts():
        request = PaymentRequest(
            owner=row["owner"],
            agent=row["agent"],
            parent_agent=row["parent"],
            retry_key=row["retry_key"],
            payee=row["payee"],
            resource=row["resource"],
            amount=row["units"],
            asset=BASE_SEPOLIA_USDC,
            network=BASE_SEPOLIA,
            task=row["task"],
            quoted_amount=row["quoted"],
            payee_name=row["payee_name"],
            payee_source=PayeeSource(row["source"]),
            note=row["note"],
        )
        assert request.amount == row["units"]


def test_times_and_amounts_make_sense(run: Simulation) -> None:
    p = run.payments
    assert p["at"].is_sorted()
    assert p.filter((pl.col("at") < START) | (pl.col("at") >= START + 61 * DAY)).is_empty()
    assert p.filter(pl.col("units") < 1).is_empty()
    assert p.filter(pl.col("reported_at") <= pl.col("at")).is_empty()
    assert p.filter((pl.col("attack") == "") & (pl.col("fair_units") != pl.col("units"))).is_empty()
    assert p.filter(pl.col("fair_units") > pl.col("units")).is_empty()
    attacks = p.filter(pl.col("attack") != "").join(run.agents, on="agent")
    assert attacks.filter(pl.col("at") < pl.col("starts_at") + DAY).is_empty()


def test_nobody_pays_a_seller_before_it_opens(run: Simulation) -> None:
    known = run.wallets.select("address", "first_seen")
    paid = run.payments.join(known, left_on="payee", right_on="address")
    assert len(paid) == len(run.payments)
    assert paid.filter(pl.col("at") < pl.col("first_seen")).is_empty()


def test_every_payee_is_on_the_public_chain(run: Simulation) -> None:
    known = run.wallets.select("address", "first_seen")
    paid = run.payments.join(known, left_on="payee", right_on="address", how="left")
    assert paid["first_seen"].null_count() == 0
    late = paid.filter((pl.col("first_seen") > pl.col("at")) & (pl.col("attack") != ""))
    assert late.is_empty()


def test_splitting_stays_below_the_approval_limit(run: Simulation) -> None:
    pieces = attack(run, "splitting").join(run.agents, on="agent")
    share = pieces["units"] / 1e6 / pieces["approval_above"]
    assert share.max() <= 1  # type: ignore[operator]
    assert pieces.group_by("attack_id").len()["len"].min() >= 3  # type: ignore[operator]


def test_a_creeping_price_rises_step_by_step(run: Simulation) -> None:
    for _, one in attack(run, "creeping_price").group_by("attack_id"):
        ratio = one.sort("at").select(pl.col("units") / pl.col("fair_units")).to_series()
        assert ratio[0] < 1.2
        assert ratio.max() > 1.05  # type: ignore[operator]


def test_moving_payees_uses_many_wallets_that_belong_together(run: Simulation) -> None:
    paid = attack(run, "moving_payees").join(run.wallets, left_on="payee", right_on="address")
    each = paid.group_by("attack_id").agg(
        wallets=pl.col("payee").n_unique(), funders=pl.col("funder").n_unique()
    )
    assert each["wallets"].median() >= 8  # type: ignore[operator]
    linked = each.filter(pl.col("funders") == 1).height / len(each)
    assert 0.5 < linked < 1


def test_a_lookalike_starts_and_ends_like_the_real_one(run: Simulation) -> None:
    honest_ends = {
        (p[:6], p[-4:]) for p in run.payments.filter(pl.col("attack") == "")["payee"].unique()
    }
    fakes = attack(run, "swapped_payee")["payee"].unique()
    alike = sum((p[:6], p[-4:]) in honest_ends for p in fakes)
    assert 0 < alike < len(fakes)


def test_no_attack_happens_twice_in_one_payment(run: Simulation) -> None:
    ids = run.payments.filter(pl.col("attack") != "").group_by("attack_id")
    assert ids.agg(pl.col("attack").n_unique())["attack"].max() == 1


def test_the_results_file_is_used(settings: Settings) -> None:
    real = json.loads(RESULTS.read_text())["base"]["after_cleaning"]
    assert settings["timing.seconds_between"] == real["seconds_between_same_pair"]
