"""Tools the research agent may call (allow-listed in the registry)."""

from src.tools.base import Tool, ToolRegistry, ToolResult
from src.tools.calculator import calculator_tool
from src.tools.fetch_page import fetch_page_tool
from src.tools.web_search import web_search_tool, tavily_search


def default_registry() -> ToolRegistry:
    return ToolRegistry([web_search_tool, fetch_page_tool, calculator_tool])


__all__ = ["Tool", "ToolRegistry", "ToolResult", "default_registry", "tavily_search"]
