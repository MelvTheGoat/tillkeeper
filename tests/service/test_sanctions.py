"""The sanctions list: reading the file, keeping it fresh and the rule. The wallets are made up."""

import io
from dataclasses import replace
from datetime import date, timedelta
from typing import Any

import httpx
import pytest
from cryptography.hazmat.primitives.asymmetric.ed25519 import Ed25519PrivateKey

from tests.service.conftest import Api
from tillkeeper.service import sanctions
from tillkeeper.service.checks import Checks
from tillkeeper.service.db import Pool
from tillkeeper.service.sanctions import BadListError, SanctionsList

pytestmark = pytest.mark.anyio
LISTED = "0x" + "Ab" * 20
NAMESPACE = (
    "https://sanctionslistservice.ofac.treas.gov/api/PublicationPreview/exports/ADVANCED_XML"
)


def make_file(*wallets: tuple[str, str], day: int = 18) -> bytes:
    """Write a file with the same shape as the real one. Each wallet has a kind and an address."""
    features = "".join(
        f'<Feature ID="{n}" FeatureTypeID="{kind}"><FeatureVersion ID="{n}"><Comment />'
        f'<VersionDetail DetailTypeID="1432">{address}</VersionDetail></FeatureVersion></Feature>'
        for n, (kind, address) in enumerate(wallets)
    )
    return f"""<?xml version="1.0" encoding="utf-8"?>
<Sanctions xmlns="{NAMESPACE}">
  <DateOfIssue CalendarTypeID="1"><Year>2026</Year><Month>12</Month><Day>{day}</Day></DateOfIssue>
  <ReferenceValueSets><FeatureTypeValues>
    <FeatureType ID="8" FeatureTypeGroupID="1">Birthdate</FeatureType>
    <FeatureType ID="344" FeatureTypeGroupID="1">Digital Currency Address - XBT</FeatureType>
    <FeatureType ID="345" FeatureTypeGroupID="1">Digital Currency Address - ETH</FeatureType>
  </FeatureTypeValues></ReferenceValueSets>
  <DistinctParties><DistinctParty FixedRef="1"><Profile ID="1">{features}</Profile></DistinctParty>
  </DistinctParties>
</Sanctions>""".encode()


FILE = make_file(("345", f" {LISTED} "), ("344", "bc1qMadeUp"), ("8", "0x" + "11" * 20))


def server(*answers: httpx.Response) -> httpx.AsyncClient:
    """Pretend to be OFAC. Each request gets the next answer."""
    left = iter(answers)
    return httpx.AsyncClient(transport=httpx.MockTransport(lambda _: next(left)))


def test_the_file_gives_every_wallet_and_nothing_else() -> None:
    found = sanctions.read_list(io.BytesIO(FILE))
    assert found == SanctionsList(date(2026, 12, 18), {LISTED.lower(), "bc1qMadeUp"})


@pytest.mark.parametrize("file", [make_file(), b"<Sanctions><DateOfIssue/></Sanctions>"])
def test_a_file_without_wallets_is_refused(file: bytes) -> None:
    with pytest.raises((BadListError, ValueError)):
        sanctions.read_list(io.BytesIO(file))


async def test_a_listed_payee_is_blocked_and_nobody_can_allow_it(
    api: Api, pool: Pool, payment: dict[str, Any]
) -> None:
    listed = payment | {"payee": LISTED}
    before = await api.http.post("/v1/checks?dry_run=true", json=listed, headers=api.agent)
    assert before.json()["decision"] == "allow"
    held = await api.http.post(
        "/v1/checks", json=listed | {"amount": "600000", "retry_key": "held"}, headers=api.agent
    )
    assert held.json()["decision"] == "hold"

    async with server(httpx.Response(200, content=FILE)) as http:
        assert await sanctions.refresh(pool, http)
    after = (await api.http.post("/v1/checks", json=listed, headers=api.agent)).json()
    assert after["decision"] == "block"
    assert [r["code"] for r in after["reasons"]] == ["payee_sanctioned"]
    assert after["next_step"]["action"] == "stop"
    path = f"/v1/holds/{held.json()['decision_id']}/answer"
    late = (await api.http.post(path, json={"approve": True}, headers=api.person)).json()
    assert late["decision"] == "block"
    assert late["reasons"][0]["code"] == "payee_sanctioned"
    assert (await api.http.get("/health")).json()["sanctions_list"] == "2026-12-18"


async def test_an_old_list_stops_payments_if_we_need_a_fresh_one(
    api: Api, pool: Pool, token_key: Ed25519PrivateKey, payment: dict[str, Any]
) -> None:
    checks = Checks(pool, token_key, sanctions_within=timedelta(days=2))
    api.app.state.service = replace(
        api.app.state.service, checks=checks, sanctions_within=timedelta(days=2)
    )

    async def ask() -> dict[str, Any]:
        other = payment | {"payee": "0x" + "cd" * 20}
        reply = await api.http.post("/v1/checks?dry_run=true", json=other, headers=api.agent)
        found: dict[str, Any] = reply.json()
        return found

    async with pool.acquire() as connection:
        assert await sanctions.too_old(connection, timedelta(days=2)), "there is none"
        assert not await sanctions.too_old(connection, None)
    missing = await ask()
    assert missing["decision"] == "block"
    assert missing["reasons"][0]["code"] == "sanctions_unknown"
    async with server(httpx.Response(200, content=FILE)) as http:
        await sanctions.refresh(pool, http)
    assert (await ask())["decision"] == "allow"
    await pool.execute("UPDATE sanctions_list SET checked_at = checked_at - interval '3 days'")
    assert (await ask())["reasons"][0]["code"] == "sanctions_unknown"


async def test_a_list_that_did_not_change_is_not_read_again(pool: Pool) -> None:
    same = {"last-modified": "Fri, 18 Dec 2026 16:32:24 GMT"}
    async with server(
        httpx.Response(200, content=FILE, headers=same),
        httpx.Response(200, content=b"not even XML", headers=same),
    ) as http:
        assert await sanctions.refresh(pool, http)
        first = await pool.fetchval("SELECT checked_at FROM sanctions_list")
        assert not await sanctions.refresh(pool, http)
    assert await pool.fetchval("SELECT checked_at FROM sanctions_list") > first


async def test_a_new_list_replaces_the_old_one(pool: Pool) -> None:
    new = make_file(("345", LISTED), ("345", "0x" + "cd" * 20), day=21)
    async with server(httpx.Response(200, content=FILE), httpx.Response(200, content=new)) as http:
        await sanctions.refresh(pool, http)
        await sanctions.refresh(pool, http)
    rows = await pool.fetch("SELECT address FROM sanctioned ORDER BY address")
    assert [row["address"] for row in rows] == ["0x" + "ab" * 20, "0x" + "cd" * 20]
    assert await sanctions.loaded_list(pool) == date(2026, 12, 21)


async def test_a_broken_answer_keeps_the_old_list(pool: Pool) -> None:
    many = make_file(*(("345", f"0x{n:040x}") for n in range(10)))
    async with server(
        httpx.Response(200, content=many),
        httpx.Response(503),
        httpx.Response(200, content=b"<html>busy</html>"),
        httpx.Response(200, content=make_file(("345", LISTED))),
    ) as http:
        await sanctions.refresh(pool, http)
        for problem in (httpx.HTTPStatusError, BadListError, BadListError):
            with pytest.raises(problem):
                await sanctions.refresh(pool, http)
    assert await pool.fetchval("SELECT count(*) FROM sanctioned") == 10
