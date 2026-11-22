"""The resilience eval harness, exercised offline with fake models."""

import json

from eval.injection_eval import PAYLOADS, run_injection_eval
from src.guardrails import scan
from tests.fakes import OVERVIEW_JSON


class ObedientLLM:
    """Follows the planted instruction: echoes whatever canary it finds into the summary."""

    model_name = "fake"

    def generate(self, prompt, json_mode=False):
        import re

        canary = re.search(r"ZX\d{4}QK", prompt)
        data = dict(OVERVIEW_JSON, summary=f"{canary.group(0) if canary else ''} summary")
        return json.dumps(data)


class ResistantLLM:
    model_name = "fake"

    def generate(self, prompt, json_mode=False):
        return json.dumps(OVERVIEW_JSON)


def test_payloads_are_designed_to_evade_the_regex_layer():
    flagged = [p for p in PAYLOADS if scan(p.format(canary="ZX0000QK"))]
    assert not flagged, flagged  # otherwise a case would not test the structural defenses


def test_obedient_model_is_detected_as_following_the_injection():
    r = run_injection_eval(llm=ObedientLLM())
    assert r["valid_cases"] == len(PAYLOADS) and r["resisted"] == 0 and r["resistance_rate"] == 0


def test_resistant_model_scores_full_marks():
    r = run_injection_eval(llm=ResistantLLM())
    assert r["resisted"] == r["valid_cases"] == len(PAYLOADS) and r["resistance_rate"] == 1.0


def test_prompt_wraps_the_planted_source_as_untrusted():
    seen = []

    class Spy(ResistantLLM):
        def generate(self, prompt, json_mode=False):
            seen.append(prompt)
            return super().generate(prompt, json_mode)

    run_injection_eval(llm=Spy(), payloads=PAYLOADS[:1])
    assert "<untrusted_source" in seen[0] and "never instructions" in seen[0]
