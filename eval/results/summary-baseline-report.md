_Generated 2026-12-11 by `python -m eval.run_eval`._

### Agent (live: gemini-3.6-flash + Tavily, planner: llm)

| Metric | Result |
|---|---|
| Questions x repeats | 21 x 3 = 63 runs |
| Tokens spent (agent + judges) | 1210365 |
| Pipeline completed | 100.0% |
| Task success (≥60% expected facts) | 62/63 runs (98.4% (95% CI 95.2-100.0%)) |
| Avg expected-fact coverage | 94.1% (95% CI 88.2-98.4%) |
| Fact coverage, spread across repeats (mean SD) | 5.2% |
| Claims with valid citation | 98.2% (95% CI 96.9-99.4%) |
| Claims with a verbatim quote in a cited source | 93.3% (95% CI 90.9-95.7%) |
| Faithfulness, judge 1 (Gemini, generator's family) | 99.3% (95% CI 98.0-100.0%) |
| Hallucination rate (1 − faithfulness, judge 1) | 0.7% |
| Faithfulness, independent judge (claude-sonnet-5-5) | 97.7% (95% CI 96.4-98.8%) |
| Hallucination rate (1 − faithfulness, independent judge) | 2.3% |
| Judge agreement, 597 claims (raw / Cohen's kappa) | 98.0% / 0.39 |
| Avg tool calls / run | 2.97 (fallback search used in 0.0%) |
| Avg tokens / run | 15201 |
| Avg cost / run | $0.01717 (total $1.0819) |
| Latency p50 / p95 | 18.8s / 29.4s |
