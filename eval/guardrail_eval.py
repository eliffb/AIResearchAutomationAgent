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
