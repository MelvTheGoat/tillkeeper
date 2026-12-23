"""The command line tool, `tillkeeper`. It never asks questions.

It prints JSON with `--json`, or whenever the output does not go to a terminal. The exit code says
how it went, so a script needs no JSON at all.
"""

import argparse
import asyncio
import json
import os
import secrets
import sys
from collections.abc import Callable, Sequence
from importlib.metadata import version
from pathlib import Path
from typing import Any

from pydantic import BaseModel

from tillkeeper import offline
from tillkeeper.adapters import CannotRead
from tillkeeper.adapters.bank import read_file
from tillkeeper.adapters.x402 import read_required
from tillkeeper.contracts import (
    Budget,
    Decision,
    ErrorCode,
    ErrorResponse,
    OutcomeKind,
    PayeeSource,
    PayeeView,
    PaymentRequest,
    Policy,
    SpendForecast,
    Verdict,
)
from tillkeeper.quiet_log import SETUP
from tillkeeper.remote import LOCAL, Refused, Remote

EXIT_CODES = {
    0: "allow, or the command worked",
    1: "a mistake in this tool. Please report it",
    2: "the command was not written correctly",
    10: "hold: a person must answer first",
    20: "block: do not pay",
    30: "the request was refused, see the error. Do not pay",
    40: "no answer right now. Do not pay. Try again later",
}
BY_VERDICT = {Verdict.ALLOW: 0, Verdict.HOLD: 10, Verdict.BLOCK: 20}
SCHEMAS: dict[str, type[BaseModel]] = {
    "payment-request": PaymentRequest,
    "decision": Decision,
    "error": ErrorResponse,
    "policy": Policy,
}
FROM_THE_KEY = {"version", "owner", "agent"}


def _our_own(data: bytes) -> list[dict[str, Any]]:
    payment = json.loads(data)
    if not isinstance(payment, dict):
        raise CannotRead("must hold one JSON object")
    return [payment]


FORMATS: dict[str, Callable[[bytes], list[dict[str, Any]]]] = {
    "tillkeeper": _our_own,
    "x402": lambda data: [read_required(_our_own(data)[0])],
    "bank": lambda data: [payment.fields for payment in read_file(data)],
}
"""What a file can hold, and how to read it."""


def _payment_options(command: argparse.ArgumentParser) -> None:
    """Add one option for each field of a payment request."""
    for name, field in PaymentRequest.model_fields.items():
        if name in FROM_THE_KEY:
            continue
        text = (field.description or "").replace("%", "%%")
        if name == "retry_key":
            text += " If you leave it out, a new one is made and shown."
        choices = list(PayeeSource) if name == "payee_source" else None
        command.add_argument(f"--{name.replace('_', '-')}", help=text, choices=choices)


def _parser() -> argparse.ArgumentParser:
    codes = "\n".join(f"  {code:>2}  {meaning}" for code, meaning in EXIT_CODES.items())
    parser = argparse.ArgumentParser(
        prog="tillkeeper",
        description="Ask before an agent spends money.",
        epilog=(
            "settings, as environment variables:\n"
            f"  TILLKEEPER_URL  where the service is, normally {LOCAL}\n"
            "  TILLKEEPER_KEY  the agent's key\n\n"
            f"exit codes:\n{codes}"
        ),
        formatter_class=argparse.RawDescriptionHelpFormatter,
    )
    parser.add_argument("--version", action="version", version=version("tillkeeper"))
    commands = parser.add_subparsers(dest="command", required=True, metavar="command")

    def add(name: str, text: str) -> argparse.ArgumentParser:
        command = commands.add_parser(name, help=text, description=text)
        command.add_argument("--json", action="store_true", help="print JSON")
        return command

    check = add("check", "ask if a payment may be made")
    check.add_argument("--file", help="read the payment from a file, or - for standard input")
    check.add_argument(
        "--format",
        choices=list(FORMATS),
        default="tillkeeper",
        help="what is in the file: our own JSON, the message of an x402 seller, or a pain.001 file"
        " with bank payments",
    )
    check.add_argument("--dry-run", action="store_true", help="only see what the answer would be")
    _payment_options(check)
    decision = add("decision", "read a decision again, for example after a hold")
    decision.add_argument("decision_id")
    report = add("report", "say what happened after a payment")
    report.add_argument("decision_id")
    report.add_argument("outcome", choices=list(OutcomeKind))
    report.add_argument("--dry-run", action="store_true", help="check the ID, but save nothing")
    add("budget", "see what this agent may still spend")
    add("forecast", "see what this agent will probably spend, and when a budget runs out")
    payee = add("payee", "see what is known about a payee")
    payee.add_argument("payee", help="a wallet address or an account ID")
    schema = add("schema", "print the format of a request or an answer, as JSON Schema")
    schema.add_argument("name", choices=list(SCHEMAS))
    offline.add_options(add)
    add("mcp", "run the MCP server on standard input and output")
    cards = add("cards", "run the card gateway, which answers a card company")
    cards.add_argument("--host", default="127.0.0.1")
    cards.add_argument("--port", type=int, default=8403)
    serve = add("serve", "run the service. It needs PostgreSQL and Redis")
    serve.add_argument("--host", default="127.0.0.1")
    serve.add_argument("--port", type=int, default=8400)
    return parser


def _payments(args: argparse.Namespace) -> list[dict[str, Any]]:
    """Put the payments together from the file and the options."""
    found: list[dict[str, Any]] = [{}]
    if args.file:
        try:
            data = sys.stdin.buffer.read() if args.file == "-" else Path(args.file).read_bytes()
            found = FORMATS[args.format](data)
        except CannotRead as error:
            raise Refused.because(ErrorCode.INVALID_REQUEST, f"file: {error}") from error
        except (OSError, ValueError) as error:
            raise Refused.because(ErrorCode.INVALID_REQUEST, "file: cannot be read") from error
    for payment in found:
        for name in PaymentRequest.model_fields.keys() - FROM_THE_KEY:
            if (value := getattr(args, name)) is not None:
                payment[name] = value
        payment.setdefault("retry_key", secrets.token_hex(16))
    return found


def _show_decision(decision: Decision) -> str:
    lines = [f"{decision.decision.value}: {decision.amount_shown}"]
    lines += [f"  {reason.text}" for reason in decision.reasons]
    step = decision.next_step
    if step.check_again_at:
        lines.append(f"Ask again: tillkeeper decision {decision.decision_id}")
    if step.max_amount:
        lines.append(f"At most {step.max_amount} of the smallest unit could be allowed.")
    if decision.approval_token:
        lines.append("Add --json to see the approval token.")
    return "\n".join([*lines, f"Decision ID: {decision.decision_id}"])


def _show_budget(budget: Budget) -> str:
    money = budget.currency
    lines = [f"Budget of {budget.agent}"]
    if budget.per_payment is not None:
        lines.append(f"  One payment: at most {budget.per_payment} {money}")
    for line in budget.lines:
        whose = line.applies_to.replace("_", " ")
        lines.append(f"  {line.window_hours} h, {whose}: {line.left} of {line.limit} {money} left")
    worst = budget.most_it_could_lose_in_24_hours
    return "\n".join([*lines, f"  If it were hijacked now, it could lose {worst} {money} in 24 h"])


def _show_forecast(forecast: SpendForecast) -> str:
    money = forecast.currency
    lines = [f"Forecast for {forecast.agent}, from {forecast.own_days} days of its own past"]
    if forecast.borrowed_days:
        lines[0] += f" and {forecast.borrowed_days} days of other agents"
    ranges = (
        ("Next hour", forecast.next_hour),
        ("Next 24 hours", forecast.next_day),
        ("Next 30 days", forecast.next_30_days),
    )
    for name, found in ranges:
        if found is not None:
            lines.append(f"  {name}: {found.low} to {found.high} {money}, middle {found.middle}")
    if forecast.next_day is None:
        lines.append("  Too little to go on. Ask again after a day of payments.")
    for line in forecast.budgets:
        whose = line.agent or "all agents"
        likely = f", likely {line.likely_at:%Y-%m-%d %H:%M} UTC" if line.likely_at else ""
        lines.append(
            f"  Budget of {line.limit} {money} for {line.window_hours} h, {whose}:"
            f" {line.chance_next_day:.0%} chance to run out in 24 hours{likely}"
        )
    return "\n".join(lines)


def _show_payee(payee: PayeeView) -> str:
    lines = [f"Trust {payee.trust} of 100 for {payee.payee}"]
    lines += [f"  {text}" for text in payee.because]
    if payee.blocked:
        lines.append("  Payments to it are blocked.")
    return "\n".join([*lines, f"  You paid it {payee.paid_by_you} times."])


async def _check(remote: Remote, args: argparse.Namespace) -> tuple[Any, str, int]:
    """Check each payment. For a file of the bank, the strictest answer gives the exit code."""
    payments = _payments(args)
    if len(payments) > 1 and args.retry_key:
        raise Refused.because(ErrorCode.INVALID_REQUEST, "retry_key: each payment needs its own")
    decisions = [await remote.check(payment, dry_run=args.dry_run) for payment in payments]
    code = max(BY_VERDICT[decision.decision] for decision in decisions)
    if args.format != "bank":
        return decisions[0].model_dump(mode="json"), _show_decision(decisions[0]), code
    pairs = list(zip(payments, decisions, strict=True))
    data = [
        {"payee": payment["payee"], "retry_key": payment["retry_key"], **d.model_dump(mode="json")}
        for payment, d in pairs
    ]
    fine = sum(decision.decision is Verdict.ALLOW for decision in decisions)
    lines = [f"{payment['payee']}  {_show_decision(decision)}" for payment, decision in pairs]
    return data, "\n\n".join([*lines, f"{fine} of {len(decisions)} payments may be made."]), code


async def _ask(args: argparse.Namespace) -> tuple[Any, str, int]:
    """Talk to the API. Returns the data, the same as text for a person, and the exit code."""
    async with Remote.from_environment() as remote:
        if args.command == "budget":
            budget = await remote.budget()
            return budget.model_dump(mode="json"), _show_budget(budget), 0
        if args.command == "forecast":
            forecast = await remote.forecast()
            return forecast.model_dump(mode="json"), _show_forecast(forecast), 0
        if args.command == "payee":
            payee = await remote.payee(args.payee)
            return payee.model_dump(mode="json"), _show_payee(payee), 0
        if args.command == "report":
            if args.dry_run:
                await remote.decision(args.decision_id)
                return {"recorded": False}, "The ID is right. Nothing was saved.", 0
            await remote.report(args.decision_id, OutcomeKind(args.outcome))
            return {"recorded": True}, "Saved.", 0
        if args.command == "check":
            return await _check(remote, args)
        decision = await remote.decision(args.decision_id)
    code = BY_VERDICT[decision.decision]
    return decision.model_dump(mode="json"), _show_decision(decision), code


def _offline(args: argparse.Namespace) -> tuple[Any, str]:
    try:
        return offline.COMMANDS[args.command](args)
    except CannotRead as error:
        raise Refused.because(ErrorCode.INVALID_REQUEST, str(error)) from error
    except (OSError, UnicodeDecodeError) as error:
        why = f"a file cannot be read or written: {type(error).__name__}"
        raise Refused.because(ErrorCode.INVALID_REQUEST, why) from error


def run(arguments: Sequence[str] | None = None) -> int:
    """Run one command and return its exit code."""
    args = _parser().parse_args(arguments)
    as_json = args.json or not sys.stdout.isatty()
    try:
        if args.command == "schema":
            schema = SCHEMAS[args.name].model_json_schema()
            data, text, code = schema, json.dumps(schema, indent=2), 0
        elif args.command in offline.COMMANDS:
            data, text = _offline(args)
            code = 0
        elif args.command == "mcp":
            from tillkeeper.mcp_server import run_on_stdio

            asyncio.run(run_on_stdio(Remote.from_environment()))
            return 0
        elif args.command == "cards":
            import uvicorn

            from tillkeeper.card_gateway import from_environment

            app = from_environment()
            uvicorn.run(app, host=args.host, port=args.port, access_log=False, log_config=SETUP)
            return 0
        elif args.command == "serve":
            module = "tillkeeper.service"
            command = [sys.executable, "-m", module, "api", "--host", args.host]
            os.execv(sys.executable, [*command, "--port", str(args.port)])  # noqa: S606
        else:
            data, text, code = asyncio.run(_ask(args))
    except Refused as refused:
        error = refused.error
        data = {"error": error.model_dump(mode="json")}
        text = "\n".join([error.message, *(f"  {f}" for f in error.fields), error.next_step])
        code = 40 if error.retry else 30
    # The MCP server speaks only MCP on standard output.
    place = sys.stderr if args.command == "mcp" else sys.stdout
    print(json.dumps(data) if as_json else text, file=place)
    return code


def main() -> None:
    """Start here."""
    sys.exit(run())
