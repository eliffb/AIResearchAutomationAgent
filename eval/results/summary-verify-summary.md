_Generated 2026-11-23 by `python -m eval.run_eval`._

### Agent (live: gemini-3.6-flash + Tavily, planner: llm)

| Metric | Result |
|---|---|
| Questions | 3 |
| Tokens spent (agent + judges) | 81137 |
| Pipeline completed | 100.0% |
| Task success (≥60% expected facts) | 2/3 (66.7%) |
| Avg expected-fact coverage | 77.8% |
| Claims with valid citation | 95.8% |
| Faithfulness (LLM judge) | 100.0% |
| Hallucination rate (1 − faithfulness) | 0.0% |
| Ragas faithfulness | 93.8% (hallucination 6.2%) |
| Ragas answer relevancy | 69.7% |
| Judge disagreement (mean abs. diff, own vs Ragas) | 6.2% |
| Avg tool calls / run | 2.67 (fallback search used in 0.0%) |
| Avg tokens / run | 13178 |
| Avg cost / run | $0.0156 (total $0.0468) |
| Latency p50 / p95 | 16.8s / 21.0s |
