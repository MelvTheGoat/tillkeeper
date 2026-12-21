"""Secrets and personal data are found, and ordinary text is left alone.

The examples are put together from parts, so that secret scanners do not stop on this file.
"""

import pytest

from tillkeeper.service.leaks import has_personal_data, has_secret, hide

LETTERS = "a1B2c3D4e5F6g7H8i9J0"
SECRETS = [
    "0x" + "4c" * 32,
    "4C" * 32,
    "gh" + "p_" + LETTERS,
    "sk" + "_live_" + LETTERS,
    "AK" + "IA" + "ABCDEFGHIJKLMNOP",
    "ey" + "JhbGciOiJI." + LETTERS + "." + LETTERS,
    "-----BEGIN EC PRIVATE" + " KEY-----",
    "tk" + "a_" + "12345678" + "_" + LETTERS,
    "pass" + "word: " + "hunter2hunter2",
    "Private" + "-Key=" + LETTERS,
]
PERSONAL = ["ada@example.com", "ada%40example.com", "4111 1111 1111 1111", "4111-1111-1111-1111"]
ORDINARY = [
    "https://seller.example/report?id=12345",
    "0x" + "ab" * 20,
    "Buy the July report for 12.50 USDC",
    "order 2026-12-21-0001",
    "the secret to good soup",
    "1234 5678 9012 3456",
    "0000 0000 0000 0000",
    "3.14159265358979323",
]


@pytest.mark.parametrize("text", SECRETS)
def test_secrets_are_found_and_hidden(text: str) -> None:
    sentence = f"please use {text} to pay"
    assert has_secret(sentence)
    assert not has_secret(hide(sentence))
    assert "[hidden]" in hide(sentence)


@pytest.mark.parametrize("text", PERSONAL)
def test_personal_data_is_found_and_hidden(text: str) -> None:
    sentence = f"the buyer is {text}."
    assert has_personal_data(sentence)
    assert text not in hide(sentence)


@pytest.mark.parametrize("text", ORDINARY)
def test_ordinary_text_is_left_alone(text: str) -> None:
    assert not has_secret(text)
    assert not has_personal_data(text)
    assert hide(text) == text


def test_long_text_is_quick() -> None:
    """A pattern that is slow on odd text would let anyone stop the service."""
    for text in ("a" * 2000, "1 " * 1000, "a." * 1000, "a@" * 1000, "secret" * 300):
        hide(text)
