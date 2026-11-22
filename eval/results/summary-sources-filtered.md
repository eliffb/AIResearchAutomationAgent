_Generated 2026-11-23 by `python -m eval.run_eval`._

### Agent (live: gemini-3.6-flash + Tavily, planner: llm)

| Metric | Result |
|---|---|
| Questions | 3 |
| Tokens spent (agent + judges) | 74101 |
| Pipeline completed | 100.0% |
| Task success (≥60% expected facts) | 3/3 (100.0%) |
| Avg expected-fact coverage | 91.7% |
| Claims with valid citation | 100.0% |
| Faithfulness (LLM judge) | 100.0% |
| Hallucination rate (1 − faithfulness) | 0.0% |
| Ragas faithfulness | 91.5% (hallucination 8.5%) |
| Ragas answer relevancy | 67.9% |
| Judge disagreement (mean abs. diff, own vs Ragas) | 8.5% |
| Avg tool calls / run | 2.33 (fallback search used in 0.0%) |
| Avg tokens / run | 12127 |
| Avg cost / run | $0.01348 (total $0.0404) |
| Latency p50 / p95 | 67.0s / 71.7s |
