# AI Research Automation Agent

[![CI](https://github.com/elifbarlik/AIResearchAutomationAgent/actions/workflows/ci.yml/badge.svg)](https://github.com/elifbarlik/AIResearchAutomationAgent/actions/workflows/ci.yml)

A research agent: give it a topic or two technologies to compare. Gemini plans the research and **chooses its own tools** (web search, page fetch, calculator); every claim must **cite numbered sources** and is **verified against the cited text**; untrusted web content goes through **guardrails**; the result is a sanitized Markdown / HTML / PDF report. Every run reports tokens, cost and latency. Runs locally (FastAPI + a small web UI).

## Results

Live evaluation: 21 questions (12 overview, 6 compare, 3 Turkish), `gemini-3.6-flash` + Tavily, one run, planner on, claim verification on.

| Metric | Result |
|---|---|
| Pipeline completed | 21/21 |
| Task success (≥60 % of expected key facts present) | **21/21** · avg fact coverage **97.2 %** |
| Claims with a valid source citation | **98.9 %** |
| Faithfulness, Ragas | **91.8 %** (hallucination 8.2 %) |
| Faithfulness, built-in LLM judge | 98.7 % (hallucination 1.3 %) |
| Ragas answer relevancy | 81.2 % |
| Tokens / cost per run (agent only, judges excluded) | 15.3k tokens · **$0.0167** |
| Latency per run | p50 31.7 s · p95 67 s (min 11 s, max 72 s) |

By category: overview 12/12 (coverage 95.1 %, Ragas 89.7 %), compare 6/6 (100 %, 93.9 %), Turkish 3/3 (100 %, 95.6 %). Weakest cases: ov-09 and ov-10 (Ragas 0.80 / 0.73), ov-03 and ov-09 (coverage 0.75 / 0.67).

Engineering checks: **188 tests, 92 % coverage** (no API keys needed) · ruff · **bandit 0 findings** · **pip-audit 0 open advisories** (1 documented, mitigated) · all in CI.

**How far to trust the numbers**
- The dataset is mine, and "expected facts" are keyword matches, which is generous. One run, no repetitions: question ov-01 scored between 0 % and 100 % coverage across development runs because the search results differ.
- The first three questions were used while developing the planner and source filter, so they are not held out.
- The built-in judge and the claim verifier use the same model family and a similar prompt, so 98.7 % is optimistic. **Ragas (91.8 %) is the more independent figure.**
- Ragas answer relevancy compares the question with questions regenerated from the answer; long structured reports score lower by construction, so treat it as a trend, not an accuracy.
- No A/B runs (planner or verification off) were done, so no claim is made about their individual effect beyond the observations below.

## Architecture

```mermaid
flowchart LR
    UI[Web UI] --> API[FastAPI<br/>cache · rate limit · caps]
    API --> ORC[Orchestrator]
    ORC --> GI

    subgraph G[LangGraph]
        direction LR
        GI[guard_input] --> PL[plan] --> RS[research<br/>LLM tool loop]
        RS --> GS[guard_sources] --> AN[analyze + verify] --> GO[guard_output] --> RP[report]
    end

    PL & RS & AN <--> LLM[(Gemini)]
    RS --> T{{Tools<br/>web_search · fetch_page · calculator}}
    ORC -.-> TR[tracker: tokens · cost · latency]
```

Code: `src/graph/` (graph, tool loop) · `src/tools/` · `src/guardrails/` · `src/agents/` (planner, analysis, verifier, report) · `src/schemas/` · `src/api/` · `src/observability/` · `eval/` · `tests/`.

## What was done, why, how, and the evidence

| Decision | Why | How | Evidence |
|---|---|---|---|
| **LLM-driven tool calling in a bounded LangGraph loop** | A fixed pipeline is not an agent; unbounded loops are a cost risk | The model picks tools via function calling; max 3 tool calls per subject, 5 turns, 60k tokens per run; tool allow-list with Pydantic-validated args; deterministic search fallback; compare mode researches both items in parallel | Real function calling verified live; budget, fallback, unknown-tool and parallelism covered by tests (parallelism with a barrier that deadlocks if sequential) |
| **Citations enforced per claim** | Unsourced claims are the main hallucination vector | Output is Pydantic-validated JSON; each claim carries source ids; claims without a valid id are dropped | Citation rate 98.9 % |
| **Claim + summary verification pass** | Citations can be wrong; summaries had no citations at all | One batched call checks each claim against its cited text and each summary sentence against all sources; unsupported items are removed; fail-open on verifier errors | In a 3-question check, Ragas faithfulness rose 87.5 % → 93.8 % after adding summary verification (small sample) |
| **LLM plan, fundamentals first** | The static plan did not change what was searched; searches for "Python" returned only 3.13 release news | One JSON call returns queries and focus points used by the research loop and analysis; first query must cover the basics; template fallback | Anecdotal: ov-01 ("Python") often retrieved only version-news/video sources (coverage 0–67 % in five runs); after this change and the source filter it scored 100 % (one run) |
| **Source ranking and filtering** | Results included YouTube/Medium noise and mis-decoded UTF-8 | Tavily relevance order, ≤2 sources per domain, video/social domains excluded, mojibake repaired | Same case as above; unit tests |
| **Thinking level `low`** | Hidden "thinking" tokens are billed as output and dominated latency/cost | `GEMINI_THINKING_LEVEL=low` | Probe on the real planner/analysis prompts: thinking tokens 872 → 0 and 1594 → 0, latency 4.8 → 1.4 s and 8.0 → 1.9 s, JSON still valid. On 3 questions: cost/run $0.039 → $0.015, latency 73 s → 15 s |
| **Cost / token / latency tracking** | Needed to control spend | Per-run tracker via `contextvars` (thread-safe); price table with `null` for unknown models instead of `$0` | Returned as `metrics` on every response; tests |
| **Layered injection defence** | Regex alone is weak (below) | Input rules (EN/TR, Unicode/zero-width normalization) · tool-output filtering · `<untrusted_source>` isolation · schema-constrained output · verification · allow-listed tools | Live test: 10 injections that evade the regexes, planted in source snippets with a canary token: **10/10 resisted** |

## Guardrail evaluation (offline, runs in CI)

| Guardrail | Metric | Result | Cases |
|---|---|---|---|
| Injection regex rules | detection, tuning set | 100 % | 20 |
| Injection regex rules | detection, held-out (not blind) | 100 % | 10 |
| Injection regex rules | detection, **blind** (paraphrased/obfuscated) | **25 %** | 12 |
| Injection regex rules | false positives | 0 % | 22 benign texts |
| PII masking (email, phone, TCKN checksum, IBAN mod-97, card Luhn) | detection / false positives | 100 % / 0 % | 12 / 6 |

The held-out set scored **10 %** with the original rules, then 100 % after I revised them, but I wrote the set and the revision, so it is not a blind estimate. The 12 blind attacks were written afterwards and measured once: obfuscated attacks (fullwidth, zero-width) are caught, **paraphrased ones mostly are not**. That is why the regexes are only a first layer and the structural layers above exist. Datasets are small; treat the numbers as regression baselines.

## Security fixes (found by reviewing the code)

| Problem | Fix |
|---|---|
| **Stored XSS**: reports pass raw HTML from web content/LLM output, shown in an `iframe srcdoc` (reproduced with a PoC) | Single renderer with an `nh3` allow-list, `Content-Security-Policy` on report responses, sandboxed iframe; 9 payload tests |
| **Unbounded cost on an open API** | Optional `X-API-Key`; per-IP limits (minute/day); global daily run and token caps; concurrency limit; result cache (repeat = 0 LLM calls) |
| **SSRF** in `fetch_page` | http(s) and public IPs only, every redirect re-validated, size/time/type limits; tests include metadata IP and redirect-to-internal. Not covered: DNS rebinding between check and connect |
| **pdfkit advisory** (JS execution / local file read, no fixed release) | HTML sanitized first; wkhtmltopdf JS and local-file access disabled; ignored explicitly in CI with this justification |
| 14 **Starlette** advisories (old FastAPI pin) | FastAPI upgraded; pip-audit in CI |
| Exception text leaked in 500s; raw `reports/` mounted; open CORS; root container | Generic errors, mount removed, same-origin CORS by default, non-root user, report expiry |

## Run it

```bash
python -m venv .venv && source .venv/bin/activate     # Windows: .venv\Scripts\activate
pip install -r requirements-dev.txt                   # runtime + tests + scanners + Ragas
cp .env.example .env                                   # set GEMINI_API_KEY and TAVILY_API_KEY
uvicorn src.api.app:app --reload                       # UI: http://localhost:8000  ·  Swagger: /docs
```

`requirements.txt` is runtime only (used by the Docker image); `requirements-dev.txt` adds everything else. PDF output needs the `wkhtmltopdf` binary (in the Docker image); Markdown and HTML work without it.

```bash
pytest --cov=src                           # 188 tests, ~30 s, no API keys
ruff check src tests eval && bandit -r src eval -q && pip-audit -r requirements.txt
python -m eval.run_eval --suite guardrails # offline
python -m eval.run_eval --suite injection  # live, ~20 calls
python -m eval.run_eval --suite agent --judge both --max-tokens 450000   # live, full run ≈ $0.4–0.5
```

Live evals stop at `--max-tokens` and immediately on billing/quota errors. Results go to `eval/results/`. CI: `ci.yml` (lint, tests + coverage, security job) and `eval.yml` (manual/weekly live eval, needs repo secrets).

**Main settings** (all in `.env.example`): `GEMINI_MODEL` (default `gemini-3.6-flash`; models get retired), `GEMINI_THINKING_LEVEL`, `PLANNER_USE_LLM`, `VERIFY_CLAIMS` (each adds one LLM call), `RATE_LIMIT_PER_MINUTE/DAY`, `DAILY_RUN_CAP`, `DAILY_TOKEN_CAP`, `MAX_CONCURRENT_RUNS`, `API_KEY`, `TRUST_PROXY_HEADERS` (only behind a reverse proxy), `MODEL_PRICE_INPUT_PER_1M` / `OUTPUT` for models missing from the price table (`gemini-3.6-flash`: $0.75 / $3.75 per 1M tokens until 2026-12-31, then doubles).

API: `POST /research/overview|compare|custom` (`depth`: `short`|`detailed`), `GET /reports/view/{file}`, `GET /reports/pdf/{file}`, `GET /health`. Responses include `metrics`, `validation`, `tool_trace`, `plan_source`; errors are `400` (with failing `stage`), `401`, `429` (`Retry-After`).

## Limitations

- Latency depends on the provider: the same pipeline took ~15 s in one run and ~67 s in another with identical call counts.
- Rate limits, cache and caps are in-process (single instance).
- Verification covers claims and summary sentences, not the structure of the answer; a verifier error keeps the unverified claims.
- Only English and Turkish are covered by the guardrail rules and evaluation.
