"""web_search tool (Tavily)."""

import requests
from pydantic import BaseModel, Field

from src.core.config import get_settings
from src.core.text_utils import fix_mojibake
from src.guardrails import guard_search_results
from src.tools.base import Tool, ToolResult

TAVILY_ENDPOINT = "https://api.tavily.com/search"


class WebSearchArgs(BaseModel):
    query: str = Field(min_length=2, max_length=300, description="Search query")
    max_results: int = Field(default=4, ge=1, le=5, description="Number of results (1-5)")


def tavily_search(query: str, max_results: int = 4, timeout: float = 20.0) -> list[dict]:
    """Call Tavily and return [{title, url, snippet}]. Raises on HTTP/config errors."""
    settings = get_settings()
    api_key = settings.effective_search_key
    if not api_key:
        raise RuntimeError("TAVILY_API_KEY is not configured")
    payload = {"api_key": api_key, "query": query, "max_results": max_results}
    excluded = [d.strip() for d in settings.search_exclude_domains.split(",") if d.strip()]
    if excluded:
        payload["exclude_domains"] = excluded
    response = requests.post(TAVILY_ENDPOINT, json=payload, timeout=timeout)
    response.raise_for_status()
    return [
        {
            "title": fix_mojibake(r.get("title", "")),
            "url": r.get("url", ""),
            "snippet": fix_mojibake(r.get("content", "")),
            "score": r.get("score"),
        }
        for r in response.json().get("results", [])
        if r.get("url")
    ]


def _web_search(query: str, max_results: int = 4) -> ToolResult:
    results = tavily_search(query, max_results)
    # Tool output is untrusted: drop injected results and mask PII before the
    # LLM (or the report) ever sees them.
    clean, dropped = guard_search_results({"results": results})
    items = clean["results"]
    return ToolResult(
        content={"results": items, "dropped_suspicious": dropped},
        sources=items,
    )


web_search_tool = Tool(
    name="web_search",
    description="Search the web and return titles, URLs and text snippets.",
    args_model=WebSearchArgs,
    func=_web_search,
)
