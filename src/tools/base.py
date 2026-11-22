"""Tool abstraction + allow-list registry for LLM function calling."""

import logging
import time
from dataclasses import dataclass, field
from typing import Any, Callable

from pydantic import BaseModel, ValidationError

from src.observability import record_tool

logger = logging.getLogger(__name__)


@dataclass
class ToolResult:
    """Output of a tool run: ``content`` goes back to the LLM, ``sources``
    (title/url/snippet dicts) are collected by the agent for citation."""

    content: dict[str, Any]
    sources: list[dict] = field(default_factory=list)


@dataclass
class Tool:
    name: str
    description: str
    args_model: type[BaseModel]
    func: Callable[..., ToolResult]

    def declaration(self) -> dict:
        """Provider-neutral function declaration (JSON schema parameters)."""
        schema = self.args_model.model_json_schema()
        schema.pop("title", None)
        return {"name": self.name, "description": self.description, "parameters": schema}


class ToolRegistry:
    """Only tools registered here can ever be executed (allow-list)."""

    def __init__(self, tools: list[Tool]) -> None:
        self._tools = {t.name: t for t in tools}

    def names(self) -> list[str]:
        return list(self._tools)

    def declarations(self) -> list[dict]:
        return [t.declaration() for t in self._tools.values()]

    def execute(self, name: str, args: dict) -> ToolResult:
        """Validate arguments and run a tool. Errors become tool output (never raise),
        so the LLM can recover instead of crashing the run."""
        tool = self._tools.get(name)
        if tool is None:
            logger.warning("LLM requested unknown tool %r", name)
            return ToolResult({"error": f"Unknown tool '{name}'. Available: {self.names()}"})
        start = time.perf_counter()
        try:
            parsed = tool.args_model.model_validate(args or {})
            return tool.func(**parsed.model_dump())
        except ValidationError as e:
            return ToolResult({"error": f"Invalid arguments: {e.errors(include_url=False)}"})
        except Exception as e:  # tool failure must not kill the agent loop
            logger.warning("Tool %s failed: %s", name, e)
            return ToolResult({"error": f"{type(e).__name__}: {e}"})
        finally:
            record_tool(name, time.perf_counter() - start)
