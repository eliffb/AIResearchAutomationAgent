"""
Live agent evaluation (needs GEMINI_API_KEY and TAVILY_API_KEY; real API calls).

Per question it measures:
- completed:      the pipeline produced a report
- fact coverage:  share of expected key facts present in the report (each fact
                  is a list of acceptable keywords); success = coverage >= 0.6
- citation rate:  share of claims that kept a valid source citation
- faithfulness:   LLM-as-judge — share of claims supported by the cited sources
                  (hallucination rate = 1 - faithfulness)
- tokens / cost / latency / tool calls from the run tracker

Results are cached per question under eval/.cache so reruns do not spend quota.
"""

import hashlib
import json
import statistics
import time
from pathlib import Path
from typing import Optional, Union

from eval.stats import agreement_and_kappa, bootstrap_ci, sd_within
from src.core.config import get_settings
from src.core.json_utils import parse_json_response
from src.core.orchestrator import Orchestrator

DATASET = Path(__file__).parent / "dataset.jsonl"
CACHE_DIR = Path(__file__).parent / ".cache"
SUCCESS_THRESHOLD = 0.6
RAGAS_TOKENS_PER_QUESTION_ESTIMATE = 8000  # Ragas calls are not tracked; rough per-question estimate


def load_dataset() -> list[dict]:
    return [json.loads(line) for line in DATASET.read_text(encoding="utf-8").splitlines() if line.strip()]


def fact_coverage(text: str, expected_facts: list[list[str]]) -> float:
    lowered = text.lower()
    hit = sum(1 for alternatives in expected_facts if any(a.lower() in lowered for a in alternatives))
    return hit / len(expected_facts) if expected_facts else 0.0


def _claims(analysis: dict) -> list[dict]:
    """Flatten all Claim dicts ({text, source_ids}) from the structured analysis."""
    found: list[dict] = []

    def walk(node):
        if isinstance(node, dict):
            if "text" in node and "source_ids" in node:
                found.append(node)
            else:
                for v in node.values():
                    walk(v)
        elif isinstance(node, list):
            for v in node:
                walk(v)

    walk(analysis.get("claims", {}))
    return found


def judge_claims(llm, claims: list[dict], sources: dict[int, str]) -> Optional[list[bool]]:
    """One judge call per question: for each claim, is it supported by the sources it cites?

    Returns one verdict per claim (a claim the judge did not answer counts as unsupported).
    """
    if not claims:
        return None
    items = [
        {"i": i, "claim": c["text"], "evidence": [sources.get(s, "") for s in c["source_ids"]]}
        for i, c in enumerate(claims)
    ]
    prompt = (
        "You are a strict fact-checking judge. For each item decide whether the claim is "
        "supported by the evidence texts given for it (the evidence is the only allowed basis). "
        'Reply with JSON only: {"verdicts": [{"i": 0, "supported": true}, ...]} covering every i.\n\n'
        + json.dumps(items, ensure_ascii=False)
    )
    verdicts = parse_json_response(llm.generate(prompt, json_mode=True)).get("verdicts", [])
    said = {v.get("i"): v.get("supported") is True for v in verdicts}
    return [said.get(i, False) for i in range(len(claims))]


def judge_faithfulness(llm, claims: list[dict], sources: dict[int, str]) -> Optional[float]:
    """Share of claims the judge found supported (hallucination rate = 1 - this)."""
    verdicts = judge_claims(llm, claims, sources)
    return None if verdicts is None else sum(verdicts) / len(verdicts)


def _analysis_text(analysis: dict) -> str:
    """Plain answer text (summaries + claim texts, no headings/URLs) for Ragas."""
    parts: list[str] = []

    def walk(node, key=""):
        if isinstance(node, dict):
            for k, v in node.items():
                walk(v, k)
        elif isinstance(node, list):
            for v in node:
                walk(v, key)
        elif isinstance(node, str) and key in ("summary", "overview", "text"):
            parts.append(node)

    walk(analysis.get("claims", {}))
    return "\n".join(parts)


def _question_text(q: dict) -> str:
    return q["topic"] if q["mode"] == "overview" else f"Compare {q['item_a']} and {q['item_b']}"


def evaluate_question(
    orc: Orchestrator, q: dict, judge: Union[str, bool] = "own", ragas=None, indep=None
) -> dict:
    """judge: "own" | "ragas" | "both" | "none" (bool accepted: True="own", False="none").

    ``indep``: optional second judge from ANOTHER model family (e.g. AnthropicJudge). It
    reads the same claims and sources; the two judges' verdicts are compared per claim."""
    judge = {True: "own", False: "none"}.get(judge, judge)
    start = time.perf_counter()
    state, tracker = orc.run_state(
        mode=q["mode"], topic=q.get("topic"), item_a=q.get("item_a"), item_b=q.get("item_b")
    )
    # Snapshot BEFORE judging so judge tokens/latency never count as agent cost.
    run_metrics = tracker.summary()
    row: dict = {"id": q["id"], "mode": q["mode"], "completed": not state.get("error")}
    if state.get("error"):
        row.update(error=state["error"], stage=state.get("stage"), metrics=run_metrics)
        return row

    report_path = state["report"]["report_path"]
    report_text = Path(report_path).read_text(encoding="utf-8")
    analysis = state["analysis"]
    coverage = fact_coverage(report_text, q["expected_facts"])
    row.update(
        fact_coverage=round(coverage, 3),
        task_success=coverage >= SUCCESS_THRESHOLD,
        citation_rate=analysis["validation"]["citation_rate"],
        quote_support_rate=analysis["validation"].get("quote_support_rate"),
        tool_calls=len(state.get("tool_trace", [])),
        used_fallback=any(t.get("fallback") for t in state.get("tool_trace", [])),
    )
    row["metrics"] = run_metrics
    if judge != "none":
        results = state["search_results"]
        flat = results.get("results") or (results.get("item_a", []) + results.get("item_b", []))
        by_url = {r["url"]: r.get("snippet", "") for r in flat}
        snippets = {s["id"]: by_url.get(s["url"], "") for s in analysis["sources"]}
        claims = _claims(analysis)
        if judge in ("own", "both"):
            try:
                own = judge_claims(orc.llm_client, claims, snippets)
                row["own_verdicts"] = own
                row["faithfulness"] = None if own is None else sum(own) / len(own)
            except Exception as e:  # judge failure must not invalidate the run
                row["judge_error"] = str(e)
        if indep is not None:
            try:
                other = judge_claims(indep, claims, snippets)
                row["indep_verdicts"] = other
                row["indep_faithfulness"] = None if other is None else sum(other) / len(other)
            except Exception as e:
                row["indep_judge_error"] = f"{type(e).__name__}: {e}"
        if judge in ("ragas", "both") and ragas is not None:
            scores = ragas.score(_question_text(q), _analysis_text(analysis), [t for t in snippets.values() if t])
            row.update({f"ragas_{k}": v for k, v in scores.items()})
    # Judge/verifier-side tokens (own judge runs through the same tracker; Ragas uses its own
    # client and is only estimated) so the token budget reflects what was really spent.
    row["judge_tokens"] = tracker.total_tokens - run_metrics["total_tokens"] + (
        RAGAS_TOKENS_PER_QUESTION_ESTIMATE if "ragas_faithfulness" in row or "ragas_faithfulness_error" in row else 0
    )
    row["wall_seconds"] = round(time.perf_counter() - start, 2)
    return row


def is_billing_error(exc: BaseException) -> bool:
    """True for errors that retrying cannot fix: depleted prepaid credits or exhausted quota."""
    text = f"{type(exc).__name__} {exc}".lower()
    return any(m in text for m in ("402", "prepayment", "credits are depleted", "resource_exhausted", "quota"))


def _cache_key(q: dict, variant: str = "") -> Path:
    payload = json.dumps(q, sort_keys=True) + variant
    return CACHE_DIR / (hashlib.sha256(payload.encode()).hexdigest()[:16] + ".json")


def _pct(values: list[float], p: float) -> float:
    if not values:
        return 0.0
    ordered = sorted(values)
    return ordered[min(len(ordered) - 1, int(round((p / 100) * (len(ordered) - 1))))]


def _per_question(rows: list[dict], key: str) -> list[float]:
    """One value per question: the mean over its repeats (rows lacking the metric skipped)."""
    groups: dict[str, list[float]] = {}
    for r in rows:
        value = r.get(key)
        if r.get("completed") and value is not None:
            groups.setdefault(r["id"], []).append(float(value))
    return [statistics.fmean(v) for v in groups.values()]


def _interval(rows: list[dict], key: str) -> Optional[dict]:
    """Mean and 95% bootstrap interval over questions (see eval.stats.bootstrap_ci)."""
    ci = bootstrap_ci(_per_question(rows, key))
    return None if ci is None else {"mean": round(ci[0], 4), "low": round(ci[1], 4), "high": round(ci[2], 4)}


def _task_flag(r: dict) -> Optional[float]:
    return None if r.get("task_success") is None else float(r["task_success"])


def aggregate(rows: list[dict]) -> dict:
    n = len(rows)
    done = [r for r in rows if r["completed"]]
    faith = [r["faithfulness"] for r in done if r.get("faithfulness") is not None]
    r_faith = [r["ragas_faithfulness"] for r in done if r.get("ragas_faithfulness") is not None]
    r_rel = [r["ragas_answer_relevancy"] for r in done if r.get("ragas_answer_relevancy") is not None]
    both = [(r["faithfulness"], r["ragas_faithfulness"]) for r in done
            if r.get("faithfulness") is not None and r.get("ragas_faithfulness") is not None]
    latencies = [r["metrics"]["latency_ms"] for r in done]
    # None = model price unknown for that run; never average it in as $0.
    costs = [r["metrics"]["estimated_cost_usd"] for r in rows]
    cost_known = bool(costs) and all(c is not None for c in costs)
    ids = {r["id"] for r in rows}
    indep = [r for r in done if r.get("indep_verdicts") and r.get("own_verdicts")
             and len(r["indep_verdicts"]) == len(r["own_verdicts"])]
    own_all = [v for r in indep for v in r["own_verdicts"]]
    indep_all = [v for r in indep for v in r["indep_verdicts"]]
    agree = agreement_and_kappa(own_all, indep_all)
    indep_faith = [r["indep_faithfulness"] for r in done if r.get("indep_faithfulness") is not None]
    quote = [r["quote_support_rate"] for r in done if r.get("quote_support_rate") is not None]
    by_id: dict[str, list[float]] = {}
    for r in done:
        by_id.setdefault(r["id"], []).append(r["fact_coverage"])
    task_rows = [dict(r, _task=_task_flag(r)) for r in rows]
    return {
        "questions": len(ids),
        "runs": n,
        "repeats": round(n / len(ids), 2) if ids else 0,
        "intervals": {  # 95% bootstrap over questions; None with fewer than 2 questions
            "fact_coverage": _interval(rows, "fact_coverage"),
            "citation_rate": _interval(rows, "citation_rate"),
            "faithfulness": _interval(rows, "faithfulness"),
            "quote_support_rate": _interval(rows, "quote_support_rate"),
            "ragas_faithfulness": _interval(rows, "ragas_faithfulness"),
            "indep_faithfulness": _interval(rows, "indep_faithfulness"),
            "task_success": _interval(task_rows, "_task"),
        },
        "fact_coverage_sd_across_repeats": (
            round(sd, 3) if (sd := sd_within(list(by_id.values()))) is not None else None
        ),
        "avg_quote_support": round(statistics.mean(quote), 3) if quote else None,
        "indep_faithfulness": round(statistics.mean(indep_faith), 3) if indep_faith else None,
        "indep_hallucination_rate": round(1 - statistics.mean(indep_faith), 3) if indep_faith else None,
        "judge_claims_compared": len(own_all),
        "judge_agreement": round(agree[0], 3) if agree else None,
        "judge_kappa": round(agree[1], 3) if agree and agree[1] is not None else None,
        "indep_judge_errors": sum(1 for r in done if r.get("indep_judge_error")),
        "completed_rate": round(len(done) / n, 3) if n else 0,
        "task_success_rate": round(sum(1 for r in done if r.get("task_success")) / n, 3) if n else 0,
        "tasks_passed": sum(1 for r in done if r.get("task_success")),
        "avg_fact_coverage": round(statistics.mean([r["fact_coverage"] for r in done]), 3) if done else 0,
        "avg_citation_rate": round(statistics.mean([r["citation_rate"] for r in done]), 3) if done else 0,
        "avg_faithfulness": round(statistics.mean(faith), 3) if faith else None,
        "hallucination_rate": round(1 - statistics.mean(faith), 3) if faith else None,
        "ragas_faithfulness": round(statistics.mean(r_faith), 3) if r_faith else None,
        "ragas_hallucination_rate": round(1 - statistics.mean(r_faith), 3) if r_faith else None,
        "ragas_answer_relevancy": round(statistics.mean(r_rel), 3) if r_rel else None,
        # mean |own - ragas| faithfulness per question: how much the two judges disagree
        "judge_mean_abs_diff": round(statistics.mean(abs(a - b) for a, b in both), 3) if both else None,
        "avg_tool_calls": round(statistics.mean([r["tool_calls"] for r in done]), 2) if done else 0,
        "fallback_rate": round(sum(1 for r in done if r.get("used_fallback")) / len(done), 3) if done else 0,
        "avg_total_tokens": round(statistics.mean([r["metrics"]["total_tokens"] for r in done])) if done else 0,
        "avg_cost_usd": round(statistics.mean(costs), 5) if cost_known else None,
        "total_cost_usd": round(sum(costs), 4) if cost_known else None,
        "latency_p50_s": round(_pct(latencies, 50) / 1000, 1),
        "latency_p95_s": round(_pct(latencies, 95) / 1000, 1),
        "failures": [{"id": r["id"], "stage": r.get("stage"), "error": r.get("error")} for r in rows if not r["completed"]],
    }


def run_agent_eval(
    limit: Optional[int] = None, judge: str = "own", use_cache: bool = True, sleep_s: float = 4.0,
    max_tokens: Optional[int] = None, repeats: int = 1, indep_judge=None,
) -> dict:
    """judge: "own" (built-in LLM judge), "ragas", "both" or "none".

    ``repeats``: run every question this many times (search results differ between runs,
    so one run per question hides how unstable a score is). Passes are done one after the
    other, so a stop in the middle still leaves complete passes.
    ``indep_judge``: a second judge from another model family, scoring the same claims.
    ``max_tokens`` is a spending guard: once the tokens used by uncached questions
    (agent + judges) reach it, the run stops and the result is marked ``stopped_early``."""
    questions = load_dataset()[: limit or None]
    orc = Orchestrator()  # real Gemini + Tavily
    ragas = None
    if judge in ("ragas", "both"):
        from eval.ragas_judge import RagasJudge

        ragas = RagasJudge.from_settings()
    # Cached rows are only valid for the same planner mode and judge setup.
    s = get_settings()
    variant = (
        f"model={s.gemini_model}|planner={s.planner_use_llm}|verify={s.verify_claims}|judge={judge}"
        f"|quote={s.quote_policy}|indep={getattr(indep_judge, 'model_name', None)}"
    )
    CACHE_DIR.mkdir(exist_ok=True)
    rows = []
    spent = 0
    stopped_early = False
    plan = [(q, r) for r in range(max(1, repeats)) for q in questions]
    for i, (q, rep) in enumerate(plan, 1):
        if max_tokens is not None and spent >= max_tokens:
            print(f"Token budget reached ({spent} >= {max_tokens}); stopping after {i - 1} runs.")
            stopped_early = True
            break
        cache = _cache_key(q, f"{variant}|repeat={rep}")
        if use_cache and cache.exists():
            row = json.loads(cache.read_text(encoding="utf-8"))
            print(f"[{i}/{len(plan)}] {q['id']} #{rep + 1} (cached)")
        else:
            print(f"[{i}/{len(plan)}] {q['id']} #{rep + 1} ...")
            try:
                row = evaluate_question(orc, q, judge, ragas, indep=indep_judge)
            except Exception as e:
                row = {"id": q["id"], "mode": q["mode"], "completed": False,
                       "error": f"{type(e).__name__}: {e}", "stage": "exception",
                       "metrics": {"estimated_cost_usd": 0, "latency_ms": 0, "total_tokens": 0}}
                if is_billing_error(e):
                    # Out of credits / quota: every further call would fail and still hit the API.
                    print(f"Stopping: billing or quota error from the API ({str(e)[:120]})")
                    row["repeat"] = rep
                    rows.append(row)
                    stopped_early = True
                    break
            row["repeat"] = rep
            spent += row.get("metrics", {}).get("total_tokens", 0) + row.get("judge_tokens", 0)
            if row.get("completed"):  # never cache failures (often transient rate limits)
                cache.write_text(json.dumps(row, ensure_ascii=False), encoding="utf-8")
            time.sleep(sleep_s)  # stay inside free-tier rate limits
        rows.append(row)
    if ragas is not None:
        ragas.close()
    summary = aggregate(rows)
    summary["tokens_spent"] = spent
    summary["stopped_early"] = stopped_early
    summary["questions_planned"] = len(questions)
    summary["runs_planned"] = len(plan)
    if indep_judge is not None:
        summary["indep_judge"] = {
            "model": indep_judge.model_name,
            "served_by": sorted(getattr(indep_judge, "served_by", [])),
            "tokens": getattr(indep_judge, "total_tokens", None),
            "cost_usd": getattr(indep_judge, "cost_usd", None),
        }
    return {"summary": summary, "rows": rows}
