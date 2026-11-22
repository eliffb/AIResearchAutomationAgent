import pytest

from src.core.text_utils import fix_mojibake


def garble(text: str) -> str:
    """Mis-decode UTF-8 bytes the way scrapers do: cp1252, or latin-1 when cp1252 lacks a byte."""
    raw = text.encode("utf-8")
    try:
        return raw.decode("cp1252")
    except UnicodeDecodeError:
        return raw.decode("latin-1")


@pytest.mark.parametrize("original", ["Python 3.13 — Updates", "Öğrenme ve şifre", "naïve café", "“quoted”"])
def test_repairs_mis_decoded_utf8(original):
    assert fix_mojibake(garble(original)) == original


@pytest.mark.parametrize(
    "text", ["plain ascii", "Türkçe doğru metin", "AÇÃO São Paulo", "ÃO", "", "100% Å", "hâlâ kâr", "pâté"]
)
def test_leaves_correct_text_alone(text):
    assert fix_mojibake(text) == text
