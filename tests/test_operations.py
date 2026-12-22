"""The page for operators must name every setting that the code reads, and no other."""

import json
import os
import re
import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).parent.parent
PAGE = (ROOT / "docs/operations.md").read_text()
CONFIG = (ROOT / "src/tillkeeper/service/config.py").read_text()
SIGNER = (ROOT / "signer/src/tillkeeper_signer/app.py").read_text()


def test_every_setting_of_the_service_is_on_the_page() -> None:
    names = set(re.findall(r"TILLKEEPER_[A-Z_]*[A-Z]\b", CONFIG))
    # These three are put together from two parts.
    names |= {f"TILLKEEPER_PAID_CHECKS_{end}" for end in ("WALLET", "FACILITATOR", "PRICE")}
    assert '("WALLET", "FACILITATOR", "PRICE")' in CONFIG
    assert set(re.findall(r"`(TILLKEEPER_[A-Z_]+)`", PAGE)) == names


def test_every_setting_of_the_signer_is_on_the_page() -> None:
    needed = re.search(r"needed = \[(.*?)\]", SIGNER, re.DOTALL)
    assert needed
    names = {f"SIGNER_{name}" for name in re.findall(r'"([A-Z_]+)"', needed[1])}
    names |= set(re.findall(r"SIGNER_[A-Z_]*[A-Z]\b", SIGNER))
    assert set(re.findall(r"`(SIGNER_[A-Z_]+)`", PAGE)) == names


@pytest.mark.skipif(shutil.which("docker") is None, reason="needs Docker Compose")
def test_a_server_opens_only_the_web_ports() -> None:
    names = "DOMAIN EMAIL KEYS DATABASE_PASSWORD SERVICE_PASSWORD SIGNER_SECRET SHOP_WALLET"
    files = {"COMPOSE_FILE": "compose.yaml:compose.server.yaml"}
    command = "docker compose --profile playground --profile monitoring config --format json"
    made = subprocess.run(  # noqa: S603 - fixed words
        command.split(),
        env=os.environ | files | {name: f"/made-up/{name}" for name in names.split()},
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
    )
    parts = json.loads(made.stdout)["services"]
    ports = {
        name: {port["published"] for port in part.get("ports", ()) if "host_ip" not in port}
        for name, part in parts.items()
    }
    assert {name: found for name, found in ports.items() if found} == {"https": {"80", "443"}}
    # Prometheus and Grafana are open to the machine itself. We look at them through a tunnel.
    inside = {name for name, part in parts.items() if part.get("ports")} - {"https"}
    assert inside == {"prometheus", "grafana"}
    assert all(part["restart"] == "unless-stopped" for part in parts.values())
    assert "local" not in json.dumps([part.get("environment") for part in parts.values()])
