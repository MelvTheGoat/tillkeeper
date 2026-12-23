"""The command line tool, run as a program, the way an agent runs it."""

import asyncio
import base64
import json
from pathlib import Path
from typing import Any

import pytest

from tests.adapters.test_bank import file as bank_file
from tests.adapters.test_bank import one as bank_payment
from tests.service.conftest import PERSON, POLICY, REDIS, Api
from tillkeeper import cli
from tillkeeper.contracts import ERRORS
from tillkeeper.contracts.assets import BASE_SEPOLIA_USDC
from tillkeeper.service.owner import OwnerActions

pytestmark = pytest.mark.anyio
PAY = [
    *("--payee", "0x" + "ab" * 20, "--network", "eip155:84532"),
    *("--asset", "0x036CbD53842c5426634e7929541eC2318f3dCF7e"),
]


async def tillkeeper(env: dict[str, str], *words: str, stdin: str = "") -> tuple[int, Any]:
    """Run one command. Returns the exit code and the JSON it printed."""
    process = await asyncio.create_subprocess_exec(
        "tillkeeper",
        *words,
        env=env,
        stdin=asyncio.subprocess.PIPE,
        stdout=asyncio.subprocess.PIPE,
        stderr=asyncio.subprocess.PIPE,
    )
    out, error = await asyncio.wait_for(process.communicate(stdin.encode()), 20)
    assert process.returncode is not None
    assert not error, error.decode()
    return process.returncode, json.loads(out)


async def test_the_exit_code_is_the_answer(env: dict[str, str]) -> None:
    code, allowed = await tillkeeper(env, "check", *PAY, "--amount", "12500")
    assert (code, allowed["decision"]) == (0, "allow")
    assert allowed["approval_token"]
    code, held = await tillkeeper(env, "check", *PAY, "--amount", "600000")
    assert (code, held["decision"]) == (10, "hold")
    code, blocked = await tillkeeper(env, "check", *PAY, "--amount", "9000000")
    assert (code, blocked["decision"]) == (20, "block")
    assert (await tillkeeper(env, "decision", held["decision_id"]))[0] == 10
    done = await tillkeeper(env, "report", allowed["decision_id"], "delivered")
    assert done == (0, {"recorded": True})


async def test_a_dry_run_changes_nothing(api: Api, env: dict[str, str]) -> None:
    _, before = await tillkeeper(env, "budget")
    code, answer = await tillkeeper(env, "check", "--dry-run", *PAY, "--amount", "12500")
    assert (code, answer["decision"], answer["decision_id"]) == (0, "allow", "dry_run")
    assert answer["approval_token"] is None
    assert (await tillkeeper(env, "check", "--dry-run", *PAY, "--amount", "600000"))[0] == 10
    assert await tillkeeper(env, "budget") == (0, before)
    assert (await api.http.get("/v1/holds", headers=api.person)).json() == []


async def test_a_forecast_and_a_payee(env: dict[str, str]) -> None:
    code, forecast = await tillkeeper(env, "forecast")
    assert (code, forecast["agent"], forecast["own_days"]) == (0, "research-bot", 0)
    code, payee = await tillkeeper(env, "payee", "0x" + "AB" * 20)
    assert (code, payee["payee"], payee["trust"]) == (0, "0x" + "ab" * 20, 33)
    code, strange = await tillkeeper(env, "payee", "shop/../budget?x=1")
    assert (code, strange["payee"]) == (0, "shop/../budget?x=1"), "it is only a name"


async def test_a_payment_can_come_from_a_file(env: dict[str, str], payment: dict[str, Any]) -> None:
    text = json.dumps(payment)
    code, first = await tillkeeper(env, "check", "--file", "-", stdin=text)
    assert code == 0
    assert (await tillkeeper(env, "check", "--file", "-", stdin=text))[1] == first
    code, error = await tillkeeper(env, "check", "--file", "-", "--amount", "5", stdin=text)
    assert (code, error["error"]["code"]) == (30, "retry_key_reused")
    for bad in ("not json", "[1]"):
        code, error = await tillkeeper(env, "check", "--file", "-", stdin=bad)
        assert (code, error["error"]["code"]) == (30, "invalid_request")


async def test_a_file_can_have_the_format_of_others(
    env: dict[str, str], owner: OwnerActions
) -> None:
    offer = {
        "scheme": "exact",
        "network": "eip155:84532",
        "amount": "12500",
        "asset": BASE_SEPOLIA_USDC,
        "payTo": "0x" + "ab" * 20,
    }
    seller = json.dumps({"x402Version": 2, "accepts": [offer]})
    code, answer = await tillkeeper(
        env, "check", "--format", "x402", "--file", "-", "--task", "Buy it", stdin=seller
    )
    assert (code, answer["decision"], answer["amount_shown"]) == (0, "allow", "0.0125 USDC")

    accounts = 'assets = [{ network = "bank", asset = "USD" }, '
    await owner.set_policy(PERSON, POLICY.replace("assets = [", accounts))
    payments = bank_file(
        bank_payment("0.20", "USD"), bank_payment("0.60", "USD", end="INV-2"), count=2, total="0.8"
    ).decode()
    words = ("check", "--format", "bank", "--file", "-")
    code, answers = await tillkeeper(env, *words, stdin=payments)
    assert (code, [a["decision"] for a in answers]) == (10, ["allow", "hold"])
    _, again = await tillkeeper(env, *words, stdin=payments)
    assert [a["decision_id"] for a in again] == [a["decision_id"] for a in answers]

    code, error = await tillkeeper(env, *words, stdin=payments.replace(">2<", ">3<"))
    assert code == 30
    assert "NbOfTxs: says 3, but there are 2 payments" in error["error"]["fields"][0]


async def test_errors_have_their_own_codes(env: dict[str, str]) -> None:
    code, error = await tillkeeper(env, "check", "--amount", "0.5")
    assert (code, error["error"]["code"]) == (30, "invalid_request")
    assert any("payee" in field for field in error["error"]["fields"])
    code, error = await tillkeeper(env | {"TILLKEEPER_KEY": ""}, "budget")
    assert (code, error["error"]["code"]) == (30, "not_logged_in")
    nobody = env | {"TILLKEEPER_URL": "http://127.0.0.1:9"}
    code, error = await tillkeeper(nobody, "check", *PAY, "--amount", "1")
    assert (code, error["error"]["code"]) == (40, "unavailable")


@pytest.mark.parametrize("name", cli.SCHEMAS)
async def test_it_prints_the_formats(name: str, capsys: pytest.CaptureFixture[str]) -> None:
    assert cli.run(["schema", name]) == 0
    assert json.loads(capsys.readouterr().out)["type"] == "object"


async def test_a_wrong_command_ends_with_2(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as stopped:
        cli.run(["approve", "dec_1"])
    assert stopped.value.code == 2
    assert "invalid choice" in capsys.readouterr().err


def test_every_error_code_says_whether_to_try_again() -> None:
    assert {code.value for code, info in ERRORS.items() if info.retry} == {
        "too_slow",
        "too_many_requests",
        "internal_error",
        "unavailable",
    }


async def test_people_get_text(env: dict[str, str], monkeypatch: pytest.MonkeyPatch) -> None:
    """In a terminal, the answer is a few plain lines."""
    for name, value in env.items():
        monkeypatch.setenv(name, value)

    def show(*words: str) -> tuple[Any, str, int]:
        args = cli._parser().parse_args(words)
        return asyncio.run(cli._ask(args))

    _, text, code = await asyncio.to_thread(show, "check", *PAY, "--amount", "9000000")
    assert code == 20
    assert text.startswith("block: 9.00 USDC\n")
    _, text, _ = await asyncio.to_thread(show, "budget")
    assert "24 h, owner: 10 of 10 USD left" in text


async def test_a_key_made_on_the_server_works(
    database: str, env: dict[str, str], tmp_path: Path
) -> None:
    key = tmp_path / "token.key"
    key.write_text(base64.b64encode(bytes(32)).decode())
    server = {
        "PATH": env["PATH"],
        "TILLKEEPER_DATABASE_URL": database,
        "TILLKEEPER_REDIS_URL": REDIS,
        "TILLKEEPER_TOKEN_KEY_FILE": str(key),
    }
    process = await asyncio.create_subprocess_exec(
        *("python", "-m", "tillkeeper.service", "create-key", "acme", "ada", "search-helper"),
        env=server,
        stdout=asyncio.subprocess.PIPE,
    )
    out, _ = await process.communicate()
    _, budget = await tillkeeper(env | {"TILLKEEPER_KEY": out.decode().strip()}, "budget")
    assert budget["agent"] == "search-helper"
