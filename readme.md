# AI Research Automation Agent

[![CI](https://github.com/eliffb/AIResearchAutomationAgent/actions/workflows/ci.yml/badge.svg)](https://github.com/eliffb/AIResearchAutomationAgent/actions/workflows/ci.yml)

A research agent: give it a topic or two technologies to compare. Gemini plans the research and **chooses its own tools** (web search, page fetch, calculator); every claim must **cite numbered sources** and is **verified against the cited text**; untrusted web content goes through **guardrails**; the result is a sanitized Markdown / HTML / PDF report. Every run reports tokens, cost and latency. Runs locally (FastAPI + a small web UI).

**Live demo: <https://research.elifbarlik.dev>** (UI in Turkish; four saved sample reports always work, live runs are limited to a few per visitor per day to keep API spend bounded).

## Results

Live evaluation: 21 questions (12 overview, 6 compare, 3 Turkish) × **3 repeats = 63 runs**, `gemini-3.6-flash` + Tavily, planner and claim verification on. Faithfulness is scored by two judges: the generator's own model family and an **independent judge from another vendor** (Claude Sonnet 5.5). Intervals are 95 % cluster-bootstrap over questions (repeats of one question are not independent).

| Metric | Result (95 % CI) |
|---|---|
| Pipeline completed | 63/63 |
| Task success (≥60 % of expected key facts present) | 62/63 runs (98.4 %, CI 95.2–100) |
| Average fact coverage | 94.1 % (88.2–98.4), mean SD across repeats 5.2 % |
| Claims with a valid source citation | 98.2 % (96.9–99.4) |
| Claims with a **verbatim quote** found in a cited source | 93.3 % (90.9–95.7) |
| Faithfulness, same-family judge (Gemini) | 99.3 % (98.0–100) |
| **Faithfulness, independent judge (Claude Sonnet 5.5)** | **97.7 % (96.4–98.8)**, i.e. 2.3 % unsupported claims |
| Judge agreement | 98.0 % raw on 597 claims; Cohen's kappa 0.39 |
| Tokens / cost per run (agent only) | 15.2k tokens · **$0.017** |
| Latency per run | p50 18.8 s · p95 29.4 s |

How to read this honestly:
- The same-family judge is optimistic (0.7 % vs 2.3 % unsupported claims). The independent figure is the one to trust.
- Kappa is low only because about 99 % of claims are supported (the "kappa paradox"); raw agreement is 98 %. The 12 runs with any judge disagreement are in `eval/results/`.
- The dataset is mine and "expected facts" are keyword matches, which is generous. The first three questions were used while developing the planner, so they are not held out. 21 questions is small: the intervals are wide.
- The earlier single-run figures (21/21, 97.2 % coverage, 98.9 % citation) were inside this noise; the pipeline also changed (quote grounding), so they are superseded, not compared.
- Quotes cost about 15 % more tokens per run.

**A/B: what to do with a claim whose quote is not found?** I ran the same 63 runs with `QUOTE_POLICY=drop` (remove such claims) against `report` (keep and measure):

| | `report` (default) | `drop` |
|---|---|---|
| Task success | 62/63 | 62/63 |
| Fact coverage | 94.1 % | 95.0 % |
| Valid citation | 98.2 % | 92.3 % |
| Independent-judge faithfulness | 97.7 % | 97.3 % |

Dropping did not improve faithfulness (intervals overlap) and lowered the citation rate, so `report` stays the default. Raw files: `eval/results/`.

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

## Added after the first evaluation

| Change | Why | Evidence |
|---|---|---|
| **Quote-level grounding**: each claim carries a verbatim quote; a deterministic check (no LLM) verifies it appears in one cited source | A valid source id does not prove the source says it | 93.3 % of claims have a verbatim quote; weakest questions are listed in `eval/results/` (e.g. a Turkish one at 46 %) |
| **Independent judge** from another model family + bootstrap intervals + repeats | A model grading its own family is optimistic, and one run hides variance | 0.7 % vs 2.3 % unsupported claims between judges (above) |
| **Second prompt-injection layer**: an LLM classifier for retrieved snippets (off by default, `INJECTION_LLM_CHECK`), fail-open | Regexes miss paraphrased attacks | Table below |

LLM injection layer vs the regex layer (`gemini-3.6-flash`; `python -m eval.run_eval --suite injection-llm`):

| Set | Regex | LLM |
|---|---|---|
| Blind attacks (12, paraphrased/obfuscated, written before the LLM layer) | 3/12 (25 %) | **12/12** (CI 76–100 %) |
| Fresh attacks (14, EN/TR) | 0/14 | **14/14** |
| Benign texts (22) | 0 false positives | 0 |
| Hard benign texts (12, security articles that quote attacks) | **2/12** false positives | 0/12 |

Caveats: the fresh set was written by the same author as the prompt, so it is not blind; sets are small. Cost: one extra LLM call per run when enabled.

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
pytest --cov=src                           # 228 tests, ~30 s, no API keys
ruff check src tests eval && bandit -r src eval -q && pip-audit -r requirements.txt
python -m eval.run_eval --suite guardrails # offline
python -m eval.run_eval --suite injection  # live, ~20 calls
python -m eval.run_eval --suite agent --judge both --max-tokens 450000   # live, full run ≈ $0.4–0.5
```

Live evals stop at `--max-tokens` and immediately on billing/quota errors. Results go to `eval/results/`. CI: `ci.yml` (lint, tests + coverage, security job) and `eval.yml` (manual live eval, needs repo secrets).

**Main settings** (all in `.env.example`): `GEMINI_MODEL` (default `gemini-3.6-flash`; models get retired), `GEMINI_THINKING_LEVEL`, `PLANNER_USE_LLM`, `VERIFY_CLAIMS` (each adds one LLM call), `RATE_LIMIT_PER_MINUTE/DAY`, `DAILY_RUN_CAP`, `DAILY_TOKEN_CAP`, `MAX_CONCURRENT_RUNS`, `API_KEY`, `TRUST_PROXY_HEADERS` (only behind a reverse proxy), `MODEL_PRICE_INPUT_PER_1M` / `OUTPUT` for models missing from the price table (`gemini-3.6-flash`: $0.75 / $3.75 per 1M tokens until 2026-12-31, then doubles).

API: `POST /research/overview|compare|custom` (`depth`: `short`|`detailed`), `GET /reports/view/{file}`, `GET /reports/pdf/{file}`, `GET /health`. Responses include `metrics`, `validation`, `tool_trace`, `plan_source`; errors are `400` (with failing `stage`), `401`, `429` (`Retry-After`).

## Limitations

- Latency depends on the provider: the same pipeline took ~15 s in one run and ~67 s in another with identical call counts.
- Rate limits, cache and caps are in-process (single instance).
- Verification covers claims and summary sentences, not the structure of the answer; a verifier error keeps the unverified claims.
- Only English and Turkish are covered by the guardrail rules and evaluation.
