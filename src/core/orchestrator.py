"""
Orchestrator: entry point that runs the LangGraph research agent.

``Orchestrator.run`` keeps the contract the API and UI already rely on
(status / steps / report_path / view_url / pdf_url / report_html, or
``{"error", "stage"}`` on failure) and adds ``metrics`` (tokens, cost,
latency), ``validation`` (citation statistics) and ``tool_trace``.
"""

import os
from typing import Any, Optional

from src.agents.analysis import AnalysisAgent
from src.agents.planner import PlannerAgent
from src.agents.report import ReportAgent
from src.core.llm_client import GeminiClient, LLMClient
from src.graph import build_graph
from src.observability import start_run
from src.tools import ToolRegistry, default_registry


class Orchestrator:
    """Runs the plan → research (tool calling) → analyze → report graph."""

    def __init__(
        self,
        llm_client: Optional[LLMClient] = None,
        tools: Optional[ToolRegistry] = None,
    ) -> None:
        """Dependencies are injectable so tests and evals can use fakes."""
        self.llm_client = llm_client or GeminiClient()
        self.tools = tools or default_registry()
        self.planner = PlannerAgent(llm_client=self.llm_client)
        self.analysis_agent = AnalysisAgent(llm_client=self.llm_client)
        self.report_agent = ReportAgent()
        self.graph = build_graph(
            self.llm_client, self.tools, self.planner, self.analysis_agent, self.report_agent
        )

    def run_state(
        self,
        mode: str,
        topic: Optional[str] = None,
        item_a: Optional[str] = None,
        item_b: Optional[str] = None,
        depth: str = "short",
    ):
        """Run the graph and return ``(final_state, run_tracker)``.

        Exposes the raw state (search results, analysis, tool trace) for evals."""
        tracker = start_run()
        state = self.graph.invoke(
            {"mode": mode, "topic": topic, "item_a": item_a, "item_b": item_b, "depth": depth}
        )
        return state, tracker

    def run(
        self,
        mode: str,
        topic: Optional[str] = None,
        item_a: Optional[str] = None,
        item_b: Optional[str] = None,
        depth: str = "short",
    ) -> dict[str, Any]:
        """
        Execute the research agent.

        Args:
            mode: "overview" or "compare".
            topic: Subject for overview mode.
            item_a / item_b: Items for compare mode.
            depth: "short" or "detailed".

        Returns:
            On success a dict with status, mode, steps, report_path, view_url,
            report_html, pdf_path/pdf_url (if generated), validation, metrics and
            tool_trace. On failure ``{"error": str, "stage": str}`` where stage is
            one of guardrail / planning / search / analysis / report.
        """
        state, tracker = self.run_state(mode, topic, item_a, item_b, depth)

        if state.get("error"):
            return {"error": state["error"], "stage": state.get("stage", "unknown")}

        report_data = state["report"]
        report_path = report_data["report_path"]
        result: dict[str, Any] = {
            "status": "completed",
            "mode": mode,
            "topic": state.get("topic"),
            "item_a": state.get("item_a"),
            "item_b": state.get("item_b"),
            "depth": depth,
            "steps": state.get("steps", []),
            "plan_source": (state.get("plan") or {}).get("source", "template"),
            "report_path": report_path,
            # Relative on purpose: a hardcoded host breaks Railway/Docker/LAN clients.
            "view_url": f"/reports/view/{os.path.basename(report_path)}",
            "validation": state["analysis"].get("validation"),
            "tool_trace": state.get("tool_trace", []),
            "metrics": tracker.summary(),
        }
        if "report_html" in report_data:
            result["report_html"] = report_data["report_html"]
        if "pdf_path" in report_data:
            result["pdf_path"] = report_data["pdf_path"]
            result["pdf_url"] = f"/reports/pdf/{os.path.basename(report_data['pdf_path'])}"
        return result
