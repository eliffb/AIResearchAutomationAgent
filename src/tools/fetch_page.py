"""fetch_page tool: download a web page and return its readable text (SSRF-safe)."""

import ipaddress
import socket
from html.parser import HTMLParser
from urllib.parse import urljoin, urlparse

import requests
from pydantic import BaseModel, Field

from src.core.text_utils import fix_mojibake
from src.guardrails import guard_search_results
from src.tools.base import Tool, ToolResult

MAX_BYTES = 300_000
MAX_TEXT_CHARS = 4000
MAX_REDIRECTS = 3
TIMEOUT_S = 10.0


class FetchPageArgs(BaseModel):
    url: str = Field(max_length=500, description="http(s) URL of the page to read")


class _TextExtractor(HTMLParser):
    _SKIP = {"script", "style", "noscript", "svg", "head", "nav", "footer"}

    def __init__(self) -> None:
        super().__init__()
        self._depth = 0
        self.title = ""
        self._in_title = False
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag == "title":
            self._in_title = True
        if tag in self._SKIP:
            self._depth += 1

    def handle_endtag(self, tag):
        if tag == "title":
            self._in_title = False
        if tag in self._SKIP and self._depth:
            self._depth -= 1

    def handle_data(self, data):
        text = data.strip()
        if not text:
            return
        if self._in_title:
            self.title += text
        elif not self._depth:
            self.parts.append(text)


def assert_public_url(url: str) -> None:
    """Reject non-http(s) URLs and hosts that resolve to private/internal addresses."""
    parsed = urlparse(url)
    if parsed.scheme not in ("http", "https") or not parsed.hostname:
        raise ValueError("Only http(s) URLs are allowed")
    try:
        infos = socket.getaddrinfo(parsed.hostname, parsed.port or 443)
    except socket.gaierror as e:
        raise ValueError(f"Cannot resolve host: {e}") from e
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            raise ValueError("URL resolves to a non-public address")


def _download(url: str) -> tuple[str, str]:
    """Return (final_url, html), following up to MAX_REDIRECTS validated redirects."""
    for _ in range(MAX_REDIRECTS + 1):
        assert_public_url(url)
        with requests.get(
            url, timeout=TIMEOUT_S, stream=True, allow_redirects=False,
            headers={"User-Agent": "ResearchAgent/1.0"},
        ) as r:
            if r.is_redirect:
                url = urljoin(url, r.headers.get("Location", ""))
                continue
            r.raise_for_status()
            if "html" not in r.headers.get("Content-Type", "text/html").lower():
                raise ValueError("Unsupported content type (only HTML pages)")
            body = r.raw.read(MAX_BYTES, decode_content=True)
            return url, body.decode(r.encoding or "utf-8", errors="replace")
    raise ValueError("Too many redirects")


def _fetch_page(url: str) -> ToolResult:
    final_url, html = _download(url)
    parser = _TextExtractor()
    parser.feed(html)
    text = fix_mojibake(" ".join(parser.parts))[:MAX_TEXT_CHARS]
    item = {"title": fix_mojibake(parser.title) or final_url, "url": final_url, "snippet": text}

    # Page text is untrusted: same guardrails as search results.
    clean, dropped = guard_search_results({"results": [item]})
    if not clean["results"]:
        return ToolResult({"error": "Page content rejected by prompt-injection guardrail"})
    item = clean["results"][0]
    return ToolResult(content={"page": item}, sources=[item])


fetch_page_tool = Tool(
    name="fetch_page",
    description="Fetch a public web page and return its main text. Use when a search snippet is too short.",
    args_model=FetchPageArgs,
    func=_fetch_page,
)
