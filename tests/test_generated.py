"""Files made by scripts must match the code, and examples in the docs must work."""

import json
import re
import runpy
from pathlib import Path
from typing import Any

import pytest
from jsonschema import Draft202012Validator
from pydantic import BaseModel

from tillkeeper.contracts import Decision, ErrorResponse, PaymentRequest

ROOT = Path(__file__).parent.parent
SCHEMAS = runpy.run_path(str(ROOT / "scripts/write_schemas.py"))
TOKENS = runpy.run_path(str(ROOT / "scripts/write_token_examples.py"))
MODELS: dict[str, type[BaseModel]] = {
    "payment-request": PaymentRequest,
    "decision": Decision,
    "error": ErrorResponse,
}


@pytest.mark.parametrize("name", SCHEMAS["MODELS"])
def test_schema_files_are_up_to_date(name: str) -> None:
    text = (ROOT / f"schemas/{name}.json").read_text()
    assert text == SCHEMAS["schema_text"](SCHEMAS["MODELS"][name]), "run make generate"
    Draft202012Validator.check_schema(json.loads(text))


def test_token_examples_are_up_to_date() -> None:
    saved = json.loads((ROOT / "tests/data/tokens.json").read_text())
    assert saved == TOKENS["build"](), "run make generate"


def doc_examples() -> list[tuple[str, dict[str, Any]]]:
    text = (ROOT / "docs/contracts.md").read_text()
    found = re.findall(r"<!-- example: ([\w-]+) -->\n```json\n(.*?)```", text, re.DOTALL)
    return [(name, json.loads(body)) for name, body in found]


@pytest.mark.parametrize(("name", "body"), doc_examples())
def test_examples_in_the_docs_are_valid(name: str, body: dict[str, Any]) -> None:
    schema = json.loads((ROOT / f"schemas/{name}.json").read_text())
    Draft202012Validator(schema).validate(body)
    MODELS[name].model_validate(body)


def test_the_docs_show_every_format() -> None:
    assert {name for name, _ in doc_examples()} == set(MODELS)
