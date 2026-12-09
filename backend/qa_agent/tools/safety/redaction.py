"""Redact personal data and credentials *before* anything is stored or logged.

This is a pragmatic baseline (emails, card numbers, phone numbers, bearer tokens,
and ``password=``/``api_key=`` style values), not a complete PII solution. Extend
the patterns as real targets reveal what they leak.
"""

import re
from typing import Any

REDACTED = "[REDACTED]"

_EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")
_BEARER = re.compile(r"(?i)\b(bearer|basic)\s+[A-Za-z0-9._~+/=-]{8,}")
_KEYED_SECRET = re.compile(
    r"(?i)([\"']?(?:x-api-key|api[_-]?key|password|passwd|secret|token)[\"']?\s*[:=]\s*[\"']?)"
    r"([^\s\"',;&]+)"
)
_CARD = re.compile(r"\b(?:\d[ -]?){13,19}\b")
_PHONE = re.compile(r"(?<!\w)\+\d{1,3}[\s.-]?\(?\d{2,4}\)?[\s.-]?\d{3,4}[\s.-]?\d{3,4}(?!\w)")


def _luhn_ok(digits: str) -> bool:
    total, flip = 0, False
    for ch in reversed(digits):
        n = int(ch)
        if flip:
            n = n * 2 - 9 if n * 2 > 9 else n * 2
        total += n
        flip = not flip
    return total % 10 == 0


def _redact_card(match: re.Match[str]) -> str:
    digits = re.sub(r"\D", "", match.group(0))
    # The Luhn check avoids wiping out ordinary long numbers such as ids.
    return REDACTED if 13 <= len(digits) <= 19 and _luhn_ok(digits) else match.group(0)


def redact_text(text: str) -> str:
    text = _BEARER.sub(lambda m: f"{m.group(1)} {REDACTED}", text)
    text = _KEYED_SECRET.sub(lambda m: f"{m.group(1)}{REDACTED}", text)
    text = _EMAIL.sub(REDACTED, text)
    text = _CARD.sub(_redact_card, text)
    return _PHONE.sub(REDACTED, text)


def redact_value(value: Any) -> Any:
    """Redact strings inside nested dicts/lists (used for event payloads)."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, dict):
        return {k: redact_value(v) for k, v in value.items()}
    if isinstance(value, list | tuple):
        return [redact_value(v) for v in value]
    return value
