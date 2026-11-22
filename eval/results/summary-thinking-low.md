_Generated 2026-11-23 by `python -m eval.run_eval`._

### Agent (live: gemini-3.6-flash + Tavily, planner: llm)

| Metric | Result |
|---|---|
| Questions | 3 |
| Tokens spent (agent + judges) | 82132 |
| Pipeline completed | 100.0% |
| Task success (≥60% expected facts) | 3/3 (100.0%) |
| Avg expected-fact coverage | 80.6% |
| Claims with valid citation | 100.0% |
| Faithfulness (LLM judge) | 100.0% |
| Hallucination rate (1 − faithfulness) | 0.0% |
| Ragas faithfulness | 87.5% (hallucination 12.5%) |
| Ragas answer relevancy | 70.1% |
| Judge disagreement (mean abs. diff, own vs Ragas) | 12.5% |
| Avg tool calls / run | 2.67 (fallback search used in 0.0%) |
| Avg tokens / run | 14413 |
| Avg cost / run | $0.01533 (total $0.046) |
| Latency p50 / p95 | 15.2s / 16.0s |
