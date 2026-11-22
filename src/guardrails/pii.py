"""
Sensitive-data masking (PII) for text sent to the LLM, logged, or returned.

Detects (in this order, so numeric detectors do not overlap):
IBAN, e-mail, payment card (Luhn), Turkish national ID / TCKN (checksum),
phone numbers (Turkish and international formats).
"""

import re
from typing import Any

from src.guardrails.stats import stats

_IBAN = re.compile(r"\b[A-Z]{2}\d{2}(?:[ ]?[A-Z0-9]{4}){3,7}(?:[ ]?[A-Z0-9]{1,4})?\b")
_EMAIL = re.compile(r"\b[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}\b")
_CARD = re.compile(r"\b(?:\d[ \-]?){13,19}\b")
_TCKN = re.compile(r"(?<!\d)[1-9]\d{10}(?!\d)")
# +90 532 123 45 67 / 0532 123 45 67 / (0212) 123 45 67 / +1 415-555-0100
_PHONE = re.compile(
    r"(?<!\w)(?:\+\d{1,3}[ \-]?)?(?:\(?0?\d{3}\)?[ \-]?)\d{3}[ \-]?\d{2}[ \-]?\d{2}(?!\w)"
)


def _luhn_ok(digits: str) -> bool:
    total, alt = 0, False
    for ch in reversed(digits):
        d = int(ch)
        if alt:
            d *= 2
            if d > 9:
                d -= 9
        total += d
        alt = not alt
    return total % 10 == 0


def valid_tckn(number: str) -> bool:
    """Official TCKN checksum rule."""
    if not re.fullmatch(r"[1-9]\d{10}", number):
        return False
    d = [int(c) for c in number]
    if ((sum(d[0:9:2]) * 7) - sum(d[1:8:2])) % 10 != d[9]:
        return False
    return sum(d[:10]) % 10 == d[10]


def _iban_ok(raw: str) -> bool:
    iban = raw.replace(" ", "")
    if not 15 <= len(iban) <= 34:
        return False
    rearranged = iban[4:] + iban[:4]
    try:
        value = int("".join(str(int(c, 36)) for c in rearranged))
    except ValueError:
        return False
    return value % 97 == 1


def mask_pii(text: str, record: bool = True) -> tuple[str, dict[str, int]]:
    """Return (masked_text, {pii_type: count}). Placeholders look like ``[EMAIL]``."""
    counts: dict[str, int] = {}

    def sub(pattern: re.Pattern, label: str, text: str, check=None) -> str:
        def repl(m: re.Match) -> str:
            raw = m.group(0)
            if check is not None and not check(raw):
                return raw
            counts[label] = counts.get(label, 0) + 1
            return f"[{label}]"

        return pattern.sub(repl, text)

    text = sub(_IBAN, "IBAN", text, _iban_ok)
    text = sub(_EMAIL, "EMAIL", text)
    text = sub(_CARD, "CARD", text, lambda s: _luhn_ok(re.sub(r"\D", "", s)))
    text = sub(_TCKN, "TCKN", text, valid_tckn)
    text = sub(_PHONE, "PHONE", text)

    if record:
        for label, n in counts.items():
            stats.record(f"pii_masked:{label}", n)
    return text, counts


def mask_pii_deep(obj: Any, skip_keys: frozenset[str] = frozenset({"url"})) -> Any:
    """Mask PII in every string inside nested dict/list data (URLs are left alone)."""
    if isinstance(obj, str):
        return mask_pii(obj)[0]
    if isinstance(obj, list):
        return [mask_pii_deep(v, skip_keys) for v in obj]
    if isinstance(obj, dict):
        return {
            k: (v if k in skip_keys else mask_pii_deep(v, skip_keys)) for k, v in obj.items()
        }
    return obj
