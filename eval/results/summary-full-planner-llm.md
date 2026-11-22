_Generated 2026-11-23 by `python -m eval.run_eval`._

### Agent (live: gemini-3.6-flash + Tavily, planner: llm)

| Metric | Result |
|---|---|
| Questions | 21 |
| Tokens spent (agent + judges) | 88484 |
| Pipeline completed | 100.0% |
| Task success (≥60% expected facts) | 21/21 (100.0%) |
| Avg expected-fact coverage | 97.2% |
| Claims with valid citation | 98.9% |
| Faithfulness (LLM judge) | 98.7% |
| Hallucination rate (1 − faithfulness) | 1.3% |
| Ragas faithfulness | 91.8% (hallucination 8.2%) |
| Ragas answer relevancy | 81.2% |
| Judge disagreement (mean abs. diff, own vs Ragas) | 8.6% |
| Avg tool calls / run | 2.9 (fallback search used in 0.0%) |
| Avg tokens / run | 15337 |
| Avg cost / run | $0.01672 (total $0.3511) |
| Latency p50 / p95 | 31.7s / 67.0s |
