"""Small text-cleaning helpers."""

_MOJIBAKE_MARKERS = ("â", "Ã", "Â", "Ä", "Å")  # lead characters of mis-decoded UTF-8 sequences


def fix_mojibake(text: str) -> str:
    """Repair UTF-8 text that was mis-decoded as cp1252/latin-1 (e.g. ``â€”`` for an em dash,
    ``Ã¶`` for ``ö``), which is common in scraped pages. Text that is not mojibake is returned
    unchanged: genuine strings almost never survive the round trip, so false repairs are rare."""
    if not text or not any(m in text for m in _MOJIBAKE_MARKERS):
        return text
    for encoding in ("cp1252", "latin-1"):
        try:
            return text.encode(encoding).decode("utf-8")
        except (UnicodeEncodeError, UnicodeDecodeError):
            continue
    return text
