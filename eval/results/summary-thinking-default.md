_Generated 2026-11-23 by `python -m eval.run_eval`._

### Agent (live: gemini-3.6-flash + Tavily, planner: llm)

| Metric | Result |
|---|---|
| Questions | 3 |
| Tokens spent (agent + judges) | 106271 |
| Pipeline completed | 100.0% |
| Task success (≥60% expected facts) | 3/3 (100.0%) |
| Avg expected-fact coverage | 88.9% |
| Claims with valid citation | 91.7% |
| Faithfulness (LLM judge) | 100.0% |
| Hallucination rate (1 − faithfulness) | 0.0% |
| Ragas faithfulness | 98.7% (hallucination 1.3%) |
| Ragas answer relevancy | 64.4% |
| Judge disagreement (mean abs. diff, own vs Ragas) | 1.3% |
| Avg tool calls / run | 3 (fallback search used in 0.0%) |
| Avg tokens / run | 21573 |
| Avg cost / run | $0.03938 (total $0.1181) |
| Latency p50 / p95 | 73.2s / 89.2s |
