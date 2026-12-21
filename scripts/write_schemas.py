"""Write the JSON Schema of every format to schemas/."""

import json
from pathlib import Path

from pydantic import BaseModel

from tillkeeper.contracts import Decision, ErrorResponse, PaymentRequest, Policy
from tillkeeper.service.api import make_app

OUT = Path(__file__).parent.parent / "schemas"
MODELS: dict[str, type[BaseModel]] = {
    "payment-request": PaymentRequest,
    "decision": Decision,
    "error": ErrorResponse,
    "policy": Policy,
}


def schema_text(model: type[BaseModel]) -> str:
    """Return the schema as text, the same way every time."""
    schema = {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        **model.model_json_schema(),
    }
    return json.dumps(schema, indent=2) + "\n"


if __name__ == "__main__":
    for name, model in MODELS.items():
        (OUT / f"{name}.json").write_text(schema_text(model))
    (OUT / "openapi.json").write_text(json.dumps(make_app().openapi(), indent=2) + "\n")
