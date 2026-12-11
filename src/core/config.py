"""
Configuration management using Pydantic settings.

Loads configuration from environment variables and an optional .env file.
Canonical variable names are GEMINI_API_KEY and TAVILY_API_KEY; the legacy
LLM_API_KEY / SEARCH_API_KEY names are still accepted as fallbacks.
"""

from functools import lru_cache

from pydantic_settings import BaseSettings, SettingsConfigDict


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=".env", env_file_encoding="utf-8", extra="ignore"
    )

    gemini_api_key: str | None = None
    tavily_api_key: str | None = None
    # Legacy names (fallbacks)
    llm_api_key: str | None = None
    search_api_key: str | None = None

    default_depth: str = "short"
    default_mode: str = "overview"

    # Model used for all LLM calls (override with GEMINI_MODEL; models get retired,
    # e.g. gemini-2.5-flash is closed to new API users)
    gemini_model: str = "gemini-3.6-flash"
    # Gemini 3 "thinking" level: minimal | low | medium | high | default (= model default).
    # Thinking tokens are billed as output and dominate latency/cost on this task:
    # measured on the planner/analysis prompts, `low` removed all thinking tokens and was ~4x faster.
    gemini_thinking_level: str = "low"
    # USD per 1M tokens for GEMINI_MODEL, if it is not in the built-in price table
    # (see https://ai.google.dev/pricing). Without a price, cost shows as n/a.
    model_price_input_per_1m: float | None = None
    model_price_output_per_1m: float | None = None

    # Domains excluded from web search: video/social pages have no usable text for research.
    search_exclude_domains: str = (
        "youtube.com,youtu.be,tiktok.com,facebook.com,instagram.com,pinterest.com,twitter.com,x.com"
    )

    # Second LLM pass that drops claims their cited sources do not support (+1 call per run)
    verify_claims: bool = True

    # Quote grounding: the model gives each claim a verbatim quote of a cited source and
    # the code checks that it really occurs there. "off" | "report" (measure only) | "drop"
    quote_policy: str = "report"

    # Second prompt-injection layer: an LLM reads search snippets the regexes passed
    # (+1 small call per search). Measured by `python -m eval.run_eval --suite injection-llm`.
    injection_llm_check: bool = False

    # LLM-generated research plan (one extra ~500-token call; falls back to templates)
    planner_use_llm: bool = True

    # --- API protection (the endpoints spend real money on a billed key) ---
    rate_limit_per_minute: int = 5           # research requests per client IP
    rate_limit_per_day: int = 40
    max_concurrent_runs: int = 3             # simultaneous agent runs (memory / cost)
    daily_run_cap: int = 300                 # all clients together, per UTC day
    daily_token_cap: int = 1_500_000         # all clients together, per UTC day
    result_cache_ttl_s: int = 3600           # identical requests are served from cache
    result_cache_size: int = 128
    api_key: str | None = None               # if set, /research/* requires header X-API-Key
    trust_proxy_headers: bool = False        # True behind a proxy (Railway): use X-Forwarded-For
    report_retention_hours: int = 24         # old report files are deleted

    # Agent limits (cost / abuse protection)
    max_tool_calls_per_subject: int = 3
    max_agent_turns: int = 5
    max_sources_per_subject: int = 6
    token_budget_per_run: int = 60_000

    @property
    def effective_llm_key(self) -> str | None:
        """Gemini API key, preferring GEMINI_API_KEY over legacy LLM_API_KEY."""
        return self.gemini_api_key or self.llm_api_key

    @property
    def effective_search_key(self) -> str | None:
        """Tavily API key, preferring TAVILY_API_KEY over legacy SEARCH_API_KEY."""
        return self.tavily_api_key or self.search_api_key


@lru_cache()
def get_settings() -> Settings:
    """Return the cached application settings singleton."""
    return Settings()
