"""
Safe Markdown → HTML rendering for reports.

Report text contains untrusted content (web snippets, LLM output). Python-Markdown
passes raw HTML through, so the rendered body is sanitized with an allow-list
(no scripts, event handlers, iframes, images, or non-http(s)/mailto links).
This is the single renderer used by the API, the report agent and the PDF generator.
"""

from html import escape

import markdown
import nh3

ALLOWED_TAGS = {
    "h1", "h2", "h3", "h4", "h5", "h6", "p", "br", "hr", "ul", "ol", "li", "strong", "em", "b", "i",
    "code", "pre", "blockquote", "table", "thead", "tbody", "tr", "th", "td", "a", "span", "div",
}
ALLOWED_ATTRIBUTES = {"a": {"href", "title"}, "th": {"align"}, "td": {"align"}}
ALLOWED_URL_SCHEMES = {"http", "https", "mailto"}

# CSP for report responses: no scripts, no network, inline styles only.
REPORT_CSP = "default-src 'none'; style-src 'unsafe-inline'; base-uri 'none'; form-action 'none'"

_CSS = """
        body { font-family: -apple-system, BlinkMacSystemFont, 'Segoe UI', Roboto, 'Helvetica Neue', Arial, sans-serif;
               max-width: 800px; margin: 0 auto; padding: 20px; line-height: 1.6; color: #333; }
        h1, h2, h3, h4, h5, h6 { margin-top: 1.5em; margin-bottom: 0.5em; color: #2c3e50; }
        h1 { border-bottom: 2px solid #3498db; padding-bottom: 0.3em; }
        code { background-color: #f4f4f4; padding: 2px 6px; border-radius: 3px; font-family: 'Courier New', Courier, monospace; }
        pre { background-color: #f4f4f4; padding: 15px; border-radius: 5px; overflow-x: auto; }
        pre code { background-color: transparent; padding: 0; }
        table { border-collapse: collapse; width: 100%; margin: 1em 0; }
        th, td { border: 1px solid #ddd; padding: 12px; text-align: left; }
        th { background-color: #3498db; color: white; }
        tr:nth-child(even) { background-color: #f9f9f9; }
        a { color: #3498db; text-decoration: none; }
        a:hover { text-decoration: underline; }
        blockquote { border-left: 4px solid #3498db; padding-left: 15px; color: #666; margin: 1em 0; }
"""


def markdown_to_safe_body(markdown_text: str) -> str:
    """Render Markdown to sanitized HTML (body fragment only)."""
    raw = markdown.markdown(markdown_text, extensions=["fenced_code", "tables"])
    return nh3.clean(
        raw,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
        link_rel="noopener noreferrer nofollow",
        set_tag_attribute_values={"a": {"target": "_blank"}},
    )


def render_report_html(markdown_text: str, title: str = "Report") -> str:
    """Complete, styled HTML document for a report (sanitized, title escaped)."""
    return f"""<!DOCTYPE html>
<html lang="en">
<head>
    <meta charset="UTF-8">
    <meta name="viewport" content="width=device-width, initial-scale=1.0">
    <title>{escape(title)}</title>
    <style>{_CSS}</style>
</head>
<body>
    {markdown_to_safe_body(markdown_text)}
</body>
</html>"""
