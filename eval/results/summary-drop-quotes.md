_Generated 2026-12-11 by `python -m eval.run_eval`._

### Agent (live: gemini-3.6-flash + Tavily, planner: llm)

| Metric | Result |
|---|---|
| Questions x repeats | 21 x 3 = 63 runs |
| Tokens spent (agent + judges) | 633749 |
| Pipeline completed | 100.0% |
| Task success (≥60% expected facts) | 62/63 runs (98.4% (95% CI 95.2-100.0%)) |
| Avg expected-fact coverage | 95.0% (95% CI 90.5-98.7%) |
| Fact coverage, spread across repeats (mean SD) | 5.0% |
| Claims with valid citation | 92.3% (95% CI 89.7-94.7%) |
| Claims with a verbatim quote in a cited source | 94.1% (95% CI 91.3-96.6%) |
| Faithfulness, judge 1 (Gemini, generator's family) | 98.7% (95% CI 97.8-99.5%) |
| Hallucination rate (1 − faithfulness, judge 1) | 1.3% |
| Faithfulness, independent judge (claude-sonnet-5-5) | 97.3% (95% CI 95.8-98.7%) |
| Hallucination rate (1 − faithfulness, independent judge) | 2.7% |
| Judge agreement, 567 claims (raw / Cohen's kappa) | 97.2% / 0.26 |
| Avg tool calls / run | 2.95 (fallback search used in 0.0%) |
| Avg tokens / run | 14888 |
| Avg cost / run | $0.01689 (total $1.0641) |
| Latency p50 / p95 | 19.1s / 34.9s |
