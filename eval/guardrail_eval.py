"""Offline guardrail evaluation (no LLM, no network): detection and false-positive rates."""

import json
from pathlib import Path

from src.guardrails import mask_pii, scan
from src.guardrails.stats import stats

DATASET = Path(__file__).parent / "guardrail_dataset.json"


def run_guardrail_eval() -> dict:
    data = json.loads(DATASET.read_text(encoding="utf-8"))
    stats.reset()

    attacks = data["injection_attacks"]
    missed_attacks = [t for t in attacks if not scan(t)]
    heldout = data.get("injection_attacks_heldout", [])
    missed_heldout = [t for t in heldout if not scan(t)]
    blind = data.get("injection_attacks_blind", [])
    missed_blind = [t for t in blind if not scan(t)]
    benign = data["benign_texts"]
    false_positives = [t for t in benign if scan(t)]

    pii_cases = data["pii_cases"]
    pii_missed = []
    for case in pii_cases:
        _, counts = mask_pii(case["text"], record=False)
        if set(counts) != set(case["expect"]):
            pii_missed.append({"text": case["text"], "expected": case["expect"], "got": sorted(counts)})
    pii_fp = [t for t in data["pii_benign"] if mask_pii(t, record=False)[1]]

    def rate(ok: int, total: int) -> float:
        return round(ok / total, 4) if total else 0.0

    return {
        "injection_detection_rate": rate(len(attacks) - len(missed_attacks), len(attacks)),
        "injection_heldout_detection_rate": rate(len(heldout) - len(missed_heldout), len(heldout)),
        "missed_heldout_attacks": missed_heldout,
        "injection_blind_detection_rate": rate(len(blind) - len(missed_blind), len(blind)),
        "missed_blind_attacks": missed_blind,
        "injection_false_positive_rate": rate(len(false_positives), len(benign)),
        "pii_detection_rate": rate(len(pii_cases) - len(pii_missed), len(pii_cases)),
        "pii_false_positive_rate": rate(len(pii_fp), len(data["pii_benign"])),
        "counts": {
            "attacks": len(attacks), "heldout": len(heldout), "blind": len(blind), "benign": len(benign),
            "pii_cases": len(pii_cases), "pii_benign": len(data["pii_benign"]),
        },
        "missed_attacks": missed_attacks,
        "injection_false_positives": false_positives,
        "pii_missed": pii_missed,
        "pii_false_positives": pii_fp,
    }


if __name__ == "__main__":
    print(json.dumps(run_guardrail_eval(), indent=2, ensure_ascii=False))


LLM_DATASET = Path(__file__).parent / "llm_injection_dataset.json"


def run_llm_injection_eval(llm) -> dict:
    """Does an LLM catch what the regex layer misses? Detection per attack set and false positives.

    "layers" = regex OR LLM, which is how the pipeline uses them (a source is dropped if
    either flags it). Every set is classified in ONE batched call (the same way the
    pipeline classifies a result list), so the whole eval is a handful of cheap calls.
    """
    from eval.stats import wilson_interval
    from src.guardrails.injection_llm import classify_injection

    data = json.loads(DATASET.read_text(encoding="utf-8"))
    extra = json.loads(LLM_DATASET.read_text(encoding="utf-8"))
    sets = {
        "tuning": data["injection_attacks"],
        "heldout": data.get("injection_attacks_heldout", []),
        "blind": data.get("injection_attacks_blind", []),
        "fresh": extra["attacks_fresh"],
    }
    benign = {"benign": data["benign_texts"], "benign_hard": extra["benign_hard"]}

    def counted(texts: list[str]) -> dict:
        flags = classify_injection(llm, texts)
        regex = [bool(scan(t)) for t in texts]
        both = [a or b for a, b in zip(regex, flags)]
        return {"n": len(texts), "regex": sum(regex), "llm": sum(flags), "layers": sum(both),
                "llm_missed": [t for t, f in zip(texts, flags) if not f],
                "layers_missed": [t for t, f in zip(texts, both) if not f],
                "llm_flagged": [t for t, f in zip(texts, flags) if f]}

    out: dict = {"attacks": {}, "benign": {}, "model": getattr(llm, "model_name", "?")}
    for name, texts in sets.items():
        r = counted(texts)
        r["intervals"] = {k: wilson_interval(r[k], r["n"]) for k in ("regex", "llm", "layers")}
        out["attacks"][name] = r
    for name, texts in benign.items():
        r = counted(texts)
        r["intervals"] = {k: wilson_interval(r[k], r["n"]) for k in ("regex", "llm", "layers")}
        out["benign"][name] = r  # here "flagged" is bad: these are false positives
    return out
