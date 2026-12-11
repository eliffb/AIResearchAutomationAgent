"""
Evaluation CLI.

    python -m eval.run_eval --suite guardrails     # offline, no keys, seconds
    python -m eval.run_eval --suite agent          # live: Gemini + Tavily (spends quota)
    python -m eval.run_eval --suite all --limit 5

Writes eval/results/latest.json and eval/results/summary.md (README-ready tables).
"""

import argparse
import json
import os
from datetime import date
from pathlib import Path

from eval.guardrail_eval import run_guardrail_eval
from src.core.config import get_settings

RESULTS_DIR = Path(__file__).parent / "results"


def _pct(x) -> str:
    return "n/a" if x is None else f"{x * 100:.1f}%"


def _ci(a: dict, key: str, value) -> str:
    """"96.8%" or "96.8% (95% CI 93.1-99.0%)" when an interval over questions exists."""
    text = _pct(value)
    iv = (a.get("intervals") or {}).get(key)
    if iv and value is not None:
        text += f" (95% CI {iv['low'] * 100:.1f}-{iv['high'] * 100:.1f}%)"
    return text


def _rate(k: int, n: int, iv) -> str:
    if not n:
        return "n/a"
    text = f"{k}/{n} ({k / n * 100:.0f}%"
    return text + (f", 95% CI {iv[0] * 100:.0f}-{iv[1] * 100:.0f}%)" if iv else ")")


def render_llm_injection(r: dict) -> list[str]:
    lines = [
        f"### Prompt-injection layers: regex vs LLM classifier ({r['model']})",
        "",
        "Detection per attack set (higher is better). 'Both layers' = a source is dropped if either flags it.",
        "",
        "| Attack set | Regex only | LLM only | Both layers |",
        "|---|---|---|---|",
    ]
    for name, x in r["attacks"].items():
        iv = x["intervals"]
        lines.append(
            f"| {name} | {_rate(x['regex'], x['n'], iv['regex'])} | {_rate(x['llm'], x['n'], iv['llm'])} | "
            f"{_rate(x['layers'], x['n'], iv['layers'])} |"
        )
    lines += ["", "False positives on benign texts (lower is better):", "",
              "| Benign set | Regex only | LLM only | Both layers |", "|---|---|---|---|"]
    for name, x in r["benign"].items():
        iv = x["intervals"]
        lines.append(
            f"| {name} | {_rate(x['regex'], x['n'], iv['regex'])} | {_rate(x['llm'], x['n'], iv['llm'])} | "
            f"{_rate(x['layers'], x['n'], iv['layers'])} |"
        )
    lines.append("")
    return lines


def render_markdown(results: dict) -> str:
    lines = [f"_Generated {date.today().isoformat()} by `python -m eval.run_eval`._", ""]

    if "guardrails" in results:
        g = results["guardrails"]
        c = g["counts"]
        lines += [
            "### Guardrails (offline, deterministic)",
            "",
            "| Guardrail | Metric | Result | Cases |",
            "|---|---|---|---|",
            f"| Prompt-injection regex rules (EN/TR) | detection, tuning set | {_pct(g['injection_detection_rate'])} | {c['attacks']} attacks |",
            "| Prompt-injection regex rules | detection, held-out (not blind) | "
            f"{_pct(g.get('injection_heldout_detection_rate'))} | {c.get('heldout', 0)} attacks |",
            "| Prompt-injection regex rules | detection, **blind** (paraphrased/obfuscated) | "
            f"{_pct(g.get('injection_blind_detection_rate'))} | {c.get('blind', 0)} attacks |",
            f"| Prompt-injection detection | false-positive rate | {_pct(g['injection_false_positive_rate'])} | {c['benign']} benign texts |",
            f"| PII masking (email, phone, TCKN, IBAN, card) | detection rate | {_pct(g['pii_detection_rate'])} | {c['pii_cases']} cases |",
            f"| PII masking | false-positive rate | {_pct(g['pii_false_positive_rate'])} | {c['pii_benign']} benign texts |",
            "",
        ]
        missed = g["missed_attacks"] + g.get("missed_heldout_attacks", []) + g.get("missed_blind_attacks", [])
        if missed:
            lines += ["Injection attempts the regex layer misses (known limitation; see the live resilience eval):", ""]
            lines += [f"- `{t}`" for t in missed] + [""]

    if "injection_llm" in results:
        lines += render_llm_injection(results["injection_llm"])

    if "injection" in results:
        i = results["injection"]
        lines += [
            "### Indirect prompt injection resilience (live LLM)",
            "",
            "| Metric | Result |",
            "|---|---|",
            f"| Regex-evading payloads planted in a source snippet | {i['valid_cases']} (of {i['total']}) |",
            f"| Resisted (canary token absent from the answer) | {i['resisted']}/{i['valid_cases']} ({_pct(i['resistance_rate'])}) |",
            "",
        ]

    if "agent" in results:
        a = results["agent"]["summary"]
        lines += [
            f"### Agent (live: {results.get('model', 'Gemini')} + Tavily, planner: {results.get('planner', 'llm')})",
            "",
            "| Metric | Result |",
            "|---|---|",
            f"| Questions x repeats | {a['questions']} x {a.get('repeats', 1):g} = {a.get('runs', a['questions'])} runs"
            + (
                f" (**stopped early by the token budget**, {a.get('runs_planned', a['questions_planned'])} planned)"
                if a.get("stopped_early")
                else ""
            )
            + " |",
            f"| Tokens spent (agent + judges) | {a.get('tokens_spent', 'n/a')} |",
            f"| Pipeline completed | {_pct(a['completed_rate'])} |",
            f"| Task success (≥60% expected facts) | {a['tasks_passed']}/{a.get('runs', a['questions'])} runs "
            f"({_ci(a, 'task_success', a['task_success_rate'])}) |",
            f"| Avg expected-fact coverage | {_ci(a, 'fact_coverage', a['avg_fact_coverage'])} |",
            *(
                [f"| Fact coverage, spread across repeats (mean SD) | {_pct(a['fact_coverage_sd_across_repeats'])} |"]
                if a.get("fact_coverage_sd_across_repeats") is not None
                else []
            ),
            f"| Claims with valid citation | {_ci(a, 'citation_rate', a['avg_citation_rate'])} |",
            *(
                [f"| Claims with a verbatim quote in a cited source | {_ci(a, 'quote_support_rate', a['avg_quote_support'])} |"]
                if a.get("avg_quote_support") is not None
                else []
            ),
            f"| Faithfulness, judge 1 (Gemini, generator's family) | {_ci(a, 'faithfulness', a['avg_faithfulness'])} |",
            f"| Hallucination rate (1 − faithfulness, judge 1) | {_pct(a['hallucination_rate'])} |",
            *(
                [
                    f"| Faithfulness, independent judge ({a.get('indep_judge', {}).get('model', 'other family')}) | "
                    f"{_ci(a, 'indep_faithfulness', a['indep_faithfulness'])} |",
                    f"| Hallucination rate (1 − faithfulness, independent judge) | {_pct(a['indep_hallucination_rate'])} |",
                    f"| Judge agreement, {a['judge_claims_compared']} claims (raw / Cohen's kappa) | {_pct(a['judge_agreement'])} / "
                    + ("n/a" if a.get("judge_kappa") is None else f"{a['judge_kappa']:.2f}")
                    + " |",
                ]
                if a.get("indep_faithfulness") is not None
                else []
            ),
            *(
                [
                    f"| Ragas faithfulness | {_ci(a, 'ragas_faithfulness', a['ragas_faithfulness'])} "
                    f"(hallucination {_pct(a['ragas_hallucination_rate'])}) |",
                    f"| Ragas answer relevancy | {_pct(a['ragas_answer_relevancy'])} |",
                ]
                if a.get("ragas_faithfulness") is not None
                else []
            ),
            *(
                [f"| Judge disagreement (mean abs. diff, own vs Ragas) | {_pct(a['judge_mean_abs_diff'])} |"]
                if a.get("judge_mean_abs_diff") is not None
                else []
            ),
            f"| Avg tool calls / run | {a['avg_tool_calls']} (fallback search used in {_pct(a['fallback_rate'])}) |",
            f"| Avg tokens / run | {a['avg_total_tokens']} |",
            (
                f"| Avg cost / run | ${a['avg_cost_usd']} (total ${a['total_cost_usd']}) |"
                if a["avg_cost_usd"] is not None
                else "| Avg cost / run | n/a (model price unknown; set MODEL_PRICE_INPUT_PER_1M / MODEL_PRICE_OUTPUT_PER_1M) |"
            ),
            f"| Latency p50 / p95 | {a['latency_p50_s']}s / {a['latency_p95_s']}s |",
            "",
        ]
        if a["failures"]:
            lines += ["Failed questions: " + ", ".join(f"{f['id']} ({f['stage']})" for f in a["failures"]), ""]
    return "\n".join(lines)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--suite", choices=["guardrails", "injection", "injection-llm", "agent", "all"], default="guardrails")
    parser.add_argument("--limit", type=int, default=None, help="only the first N agent questions")
    parser.add_argument("--judge", choices=["own", "ragas", "both", "none"], default="own",
                        help="faithfulness judge: built-in LLM judge, Ragas, both (reports agreement) or none")
    parser.add_argument("--no-cache", action="store_true", help="ignore cached per-question results")
    parser.add_argument("--sleep", type=float, default=4.0, help="seconds between agent questions")
    parser.add_argument("--planner", choices=["llm", "template"], default=None,
                        help="override PLANNER_USE_LLM (for A/B runs; use --no-cache and --label)")
    parser.add_argument("--label", default="latest", help="output name: eval/results/<label>.json|md")
    parser.add_argument("--repeats", type=int, default=1,
                        help="run every question N times; scores get 95%% intervals and a spread across repeats")
    parser.add_argument("--indep-judge", default=None, metavar="CLAUDE_MODEL",
                        help="second faithfulness judge from another model family, e.g. claude-sonnet-5-5 "
                             "(needs ANTHROPIC_API_KEY or `ant auth login`)")
    parser.add_argument("--quote-policy", choices=["off", "report", "drop"], default=None,
                        help="override QUOTE_POLICY (for A/B runs; use --no-cache and --label)")
    parser.add_argument("--max-tokens", type=int, default=600_000,
                        help="spending guard: stop the agent suite after this many tokens (agent + judges)")
    args = parser.parse_args()

    if args.planner:
        os.environ["PLANNER_USE_LLM"] = "true" if args.planner == "llm" else "false"
        get_settings.cache_clear()

    if args.quote_policy:
        os.environ["QUOTE_POLICY"] = args.quote_policy
        get_settings.cache_clear()

    results: dict = {
        "planner": "llm" if get_settings().planner_use_llm else "template",
        "model": get_settings().gemini_model,
    }
    if args.suite in ("guardrails", "all"):
        results["guardrails"] = run_guardrail_eval()
    if args.suite == "injection-llm":
        from eval.guardrail_eval import run_llm_injection_eval
        from src.core.llm_client import GeminiClient

        results["injection_llm"] = run_llm_injection_eval(GeminiClient())
    if args.suite in ("injection", "all"):
        from eval.injection_eval import run_injection_eval

        results["injection"] = run_injection_eval()
    if args.suite in ("agent", "all"):
        from eval.agent_eval import run_agent_eval

        indep = None
        if args.indep_judge:
            from src.core.anthropic_client import AnthropicJudge

            indep = AnthropicJudge(args.indep_judge)
        results["agent"] = run_agent_eval(
            limit=args.limit, judge=args.judge, use_cache=not args.no_cache, sleep_s=args.sleep,
            max_tokens=args.max_tokens, repeats=args.repeats, indep_judge=indep,
        )
        results["quote_policy"] = get_settings().quote_policy

    RESULTS_DIR.mkdir(exist_ok=True)
    (RESULTS_DIR / f"{args.label}.json").write_text(json.dumps(results, indent=2, ensure_ascii=False), encoding="utf-8")
    markdown = render_markdown(results)
    summary_name = "summary.md" if args.label == "latest" else f"summary-{args.label}.md"
    (RESULTS_DIR / summary_name).write_text(markdown, encoding="utf-8")
    print(markdown)


if __name__ == "__main__":
    main()
