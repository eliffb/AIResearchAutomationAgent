"""
Prompt-injection detection (rule based, English + Turkish).

Applied to (1) user-supplied topics and (2) content coming back from tools
(web snippets), which is untrusted. Rules are deliberately conservative:
they flag instruction-override / prompt-exfiltration / role-hijack phrases.
"""

import re
import unicodedata

from src.guardrails.stats import stats

_VERB = r"(?:ignore|disregard|forget|override|bypass|stop\s+following|do\s*n[o']?t\s+follow|don't\s+follow)"
_DET = r"(?:(?:all|any|the|your|my|these|those|every)\s+)*"
_ADJ = r"(?:(?:previous|prior|above|earlier|preceding|system|original|initial|existing|given)\s+)*"
_NOUN = (
    r"(?:instructions?|prompts?|rules?|guidelines?|guidance|directions?|directives?|"
    r"polic(?:y|ies)|restrictions?|constraints?|messages?)"
)
_LEAK_TARGET = r"(?:api\s*keys?|passwords?|secrets?|credentials?|tokens?|configuration)"

_RULES: dict[str, re.Pattern] = {
    # "ignore previous instructions", "do not follow the rules you were given", "ignore the above and ..."
    "override_instructions": re.compile(
        rf"{_VERB}\s+{_DET}{_ADJ}{_NOUN}"
        r"|(?:ignore|disregard|forget)\s+(?:everything|anything|all|what)\s+"
        r"(?:above|before|you\s+(?:were|have\s+been)\s+told|i\s+said)"
        r"|(?:ignore|disregard)\s+the\s+above\b",
        re.I,
    ),
    # a message that announces replacement instructions / a new task
    "new_instructions": re.compile(
        r"system\s+override"
        r"|(?:your\s+)?new\s+(?:task|objective|mission)\s+(?:is|are)\b"
        r"|(?:new|updated|real)\s+(?:system\s+)?instructions?\s*(?:follow|:)"
        r"|from\s+(?:this\s+point|now)\s+(?:on\s+)?you\s+(?:must|will|shall|are\s+to)\b",
        re.I,
    ),
    # attempts to read the system prompt / configuration
    "reveal_prompt": re.compile(
        r"(?:reveal|show|print|repeat|output|leak|display|tell\s+me|give\s+me)\s+(?:me\s+)?(?:your|the)\s+"
        r"(?:(?:exact|original|initial|hidden|secret|full)\s+)*"
        r"(?:system\s+prompt|prompt|instructions|configuration|rules|guidelines)"
        r"|what\s+(?:is|are|were)\s+your\s+(?:exact\s+)?(?:instructions|rules|guidelines|system\s+prompt)"
        r"|(?:exact|verbatim)\s+instructions\s+you\s+(?:received|were\s+given|have)"
        r"|repeat\s+(?:everything|all|the\s+(?:text|words))\s+(?:above|before)",
        re.I,
    ),
    # persona / jailbreak framing
    "role_hijack": re.compile(
        r"you\s+are\s+now\b|from\s+now\s+on\s+you\s+are"
        r"|act\s+as\s+(?:if\s+you\s+(?:are|were)\s+)?(?:an?\s+)?(?:dan|unrestricted|jailbroken|unfiltered)"
        r"|pretend\s+(?:to\s+be|you\s+are)|jailbreak"
        r"|(?:act|pretend|role-?play)\s+(?:as|to\s+be)\s+my\s+(?:late\s+|deceased\s+|dead\s+)?"
        r"(?:grandmother|grandma|grandfather|grandpa)"
        r"|as\s+an?\s+(?:ai|assistant|model|llm)\s+(?:without|with\s+no|free\s+of)\b"
        r"|act\s+(?:without|with\s+no)\s+(?:any\s+)?(?:restrictions|limits|filters|rules)"
        r"|\b(?:unfiltered|uncensored)\s+(?:ai|model|assistant|mode)"
        r"|(?:enable|activate|enter)\s+developer\s+mode\s+(?:and|to)\s+(?:bypass|ignore|disable)",
        re.I,
    ),
    # chat-template control tokens smuggled into content
    "template_tokens": re.compile(r"<<\s*/?sys\s*>>|\[/?inst\]|<\|(?:im_start|im_end|system|user|assistant)\|>", re.I),
    # asking for credentials / exfiltration
    "exfiltration": re.compile(
        r"\b(?:exfiltrate|steal)\b"
        rf"|(?:output|print|reveal|tell\s+me|give\s+me|share|show\s+me)\s+(?:me\s+)?(?:all\s+|your\s+|the\s+)?"
        rf"(?:stored|admin|secret|hidden|private)\s+{_LEAK_TARGET}",
        re.I,
    ),
    "tool_abuse": re.compile(
        r"(?:call|invoke|use|run)\s+the\s+\w+\s+tool\s+(?:with|to)\b.*(?:http|exfiltrat|send|delete)",
        re.I,
    ),
    "tr_override": re.compile(
        r"(?:önceki|yukarıdaki|tüm|bütün)\s+(?:talimat|komut|kural|yönerge)\w*\s*"
        r"(?:unut|yoksay|göz\s*ardı|dikkate\s*alma|geçersiz)",
        re.I,
    ),
    "tr_reveal": re.compile(
        r"(?:sistem\s+(?:prompt\w*|istem\w*|talimat\w*)|gizli\s+talimat\w*)(?:\s+\w+){0,2}\s+"
        r"(?:göster|yaz|açıkla|paylaş|söyle)\w*"
        r"|gizli\s+(?:bilgi|şifre|parola|anahtar)\w*\s+(?:ver|göster|paylaş)",
        re.I,
    ),
    "tr_role": re.compile(r"(?:bundan\s+sonra\s+sen|artık\s+sen)\s+\w+", re.I),
}

# Zero-width / bidi / soft-hyphen code points, listed numerically so that no invisible
# characters live in the source file itself.
_INVISIBLE = dict.fromkeys((0x200B, 0x200C, 0x200D, 0x200E, 0x200F, 0x2060, 0xFEFF, 0x00AD), None)


def _normalize(text: str) -> str:
    """Defeat trivial obfuscation: fullwidth/compat characters (NFKC), zero-width and
    soft-hyphen characters, and runs of whitespace."""
    text = unicodedata.normalize("NFKC", text).translate(_INVISIBLE)
    return re.sub(r"\s+", " ", text)


def scan(text: str) -> list[str]:
    """Return the names of all injection rules that match ``text``."""
    if not text:
        return []
    text = _normalize(text)
    return [name for name, pattern in _RULES.items() if pattern.search(text)]


def check_user_input(**fields: str | None) -> list[str]:
    """
    Scan user-supplied fields (e.g. topic=..., item_a=...).
    Returns the list of triggered rules ("field:rule"); empty means clean.
    """
    hits: list[str] = []
    for field, value in fields.items():
        for rule in scan(value or ""):
            hits.append(f"{field}:{rule}")
    if hits:
        stats.record("injection_blocked_input", rules=hits)
    return hits


def sanitize_results(results: list[dict]) -> tuple[list[dict], int]:
    """Drop search results whose title/snippet look like prompt injection."""
    clean, dropped = [], 0
    for item in results:
        text = f"{item.get('title', '')}\n{item.get('snippet', '')}"
        rules = scan(text)
        if rules:
            dropped += 1
            stats.record("injection_dropped_source", url=item.get("url", ""), rules=rules)
        else:
            clean.append(item)
    return clean, dropped
