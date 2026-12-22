"""The website's tests use saved answers of this API. They must look like the real ones."""

import json
from pathlib import Path

import pytest
from fastapi.routing import APIRoute
from pydantic import TypeAdapter

from tillkeeper.service.api import agents, people

SAVED = json.loads((Path(__file__).parents[2] / "web" / "test" / "api.json").read_text())
MODELS = {
    route.path: route.response_model
    for route in (*agents.routes, *people.routes)
    if isinstance(route, APIRoute) and "GET" in (route.methods or ())
}


@pytest.mark.parametrize("path", SAVED)
def test_the_answers_for_the_website_tests_are_up_to_date(path: str) -> None:
    model = TypeAdapter(MODELS[path])
    read = model.validate_json(json.dumps(SAVED[path]))
    assert json.loads(model.dump_json(read)) == SAVED[path]
