"""Find secrets and personal data that should not be in a payment."""

import re

_SECRET = re.compile(
    r"""
    -----BEGIN[ A-Z]*PRIVATE\ KEY-----
    | \beyJ[\w-]{8,}\.[\w-]{8,}\.[\w-]{8,}                      # a JWT
    | \b(?:AKIA|ASIA)[0-9A-Z]{16}\b                             # a cloud key
    | \b(?:gh[pousr]_|github_pat_|xox[abprs]-|sk[-_](?:live|test|proj)[-_])[\w-]{16,}
    | \btk[ah]_[\w-]{8,}_[\w-]{20,}                             # one of our own keys
    | (?:(?:api|private|priv|secret)[-_]?key|access[-_]?token|secret|passw(?:or)?d|mnemonic)
      \s*[=:]\s*[^\s&"']{8,}
    """,
    re.VERBOSE | re.IGNORECASE,
)
_LONG_HEX = re.compile(r"(?<![0-9a-fA-F])(?:0x)?[0-9a-fA-F]{64}(?![0-9a-fA-F])")
_EMAIL = re.compile(r"\b[\w.+-]+(?:@|%40)[\w-]+(?:\.[\w-]+)+\b")
_CARD = re.compile(r"(?<!\w)(?<!\d\.)(?:\d[ -]?){12,18}\d(?!\w|\.\d)")


def _is_card_number(text: str) -> bool:
    """Check the last digit of a card number, which is worked out from the others."""
    digits = [int(c) for c in text if c.isdigit()]
    total = sum(d if i % 2 == 0 else sum(divmod(2 * d, 10)) for i, d in enumerate(digits[::-1]))
    return total % 10 == 0 and len(set(digits)) > 1


def has_secret(text: str, *, is_address: bool = False) -> bool:
    """Say if the text seems to hold a key, a token or a password.

    A wallet's private key and a transaction ID look the same: 64 hex digits. Web addresses often
    hold transaction IDs, so there we look only for keys that are named, such as `api_key=`.
    """
    if _SECRET.search(text):
        return True
    return not is_address and _LONG_HEX.search(text) is not None


def has_personal_data(text: str) -> bool:
    """Say if the text seems to hold an email address or a card number."""
    return _EMAIL.search(text) is not None or any(
        _is_card_number(m.group()) for m in _CARD.finditer(text)
    )


def hide(text: str) -> str:
    """Replace secrets and personal data, so that they are not stored."""
    for pattern in (_SECRET, _LONG_HEX, _EMAIL):
        text = pattern.sub("[hidden]", text)
    return _CARD.sub(lambda m: "[hidden]" if _is_card_number(m.group()) else m.group(), text)
