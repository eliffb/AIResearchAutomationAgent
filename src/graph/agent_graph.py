"""
LangGraph orchestration of the research agent.

    guard_input → plan → research (LLM tool loop) → guard_sources
                → analyze → guard_output → report → END

Any node can set ``error``/``stage`` in the state; the graph then routes
straight to END and the caller reports which stage failed.
"""

import contextvars
from concurrent.futures import ThreadPoolExecutor
from typing import Any, Optional, TypedDict

from langgraph.graph import END, StateGraph

from src.agents.analysis import AnalysisAgent
from src.agents.planner import PlannerAgent
from src.agents.report import ReportAgent
from src.core.llm_client import LLMClient
from src.graph.research import research_subject
from src.guardrails import check_user_input, guard_search_results, mask_pii
from src.guardrails.output import guard_output
from src.observability import span
from src.tools import ToolRegistry


class AgentState(TypedDict, total=False):
    # input
    mode: str
    topic: Optional[str]
    item_a: Optional[str]
    item_b: Optional[str]
    depth: str
    # produced by nodes
    steps: list
    plan: dict
    search_results: dict
    tool_trace: list
    analysis: dict
    report: dict
    # failure
    error: str
    stage: str


def _fail(stage: str, error: str) -> dict:
    return {"error": error, "stage": stage}


def build_graph(
    llm: LLMClient,
    registry: ToolRegistry,
    planner: PlannerAgent,
    analysis_agent: AnalysisAgent,
    report_agent: ReportAgent,
):
    """Compile the agent graph. Dependencies are injected so tests can fake them."""

    def guard_input(state: AgentState) -> dict:
        with span("guard_input"):
            hits = check_user_input(
                topic=state.get("topic"), item_a=state.get("item_a"), item_b=state.get("item_b")
            )
            if hits:
                return _fail(
                    "guardrail",
                    f"Input rejected by prompt-injection guardrail ({', '.join(hits)})",
                )
            masked = {k: (mask_pii(state[k])[0] if state.get(k) else state.get(k))
                      for k in ("topic", "item_a", "item_b")}
            return masked

    def plan(state: AgentState) -> dict:
        with span("plan"):
            result = planner.run(
                mode=state["mode"],
                topic=state.get("topic"),
                item_a=state.get("item_a"),
                item_b=state.get("item_b"),
                depth=state.get("depth", "short"),
            )
            if not result.success:
                return _fail("planning", result.error)
            return {"steps": result.data["steps"], "plan": result.data}

    def research(state: AgentState) -> dict:
        with span("research"):
            hint = "; ".join(str(s) for s in state.get("steps", []))[:300]
            plan = state.get("plan") or {}
            focus = plan.get("focus_points", [])
            if state["mode"] == "overview":
                outcome = research_subject(
                    llm, registry, state["topic"], hint, plan.get("search_queries"), focus
                )
                return {
                    "search_results": {"results": outcome.sources},
                    "tool_trace": outcome.trace,
                }
            # The two items are independent: research them concurrently (~2x faster).
            # copy_context() carries the run tracker into the worker threads.
            with ThreadPoolExecutor(max_workers=2) as pool:
                fut_a = pool.submit(
                    contextvars.copy_context().run, research_subject,
                    llm, registry, state["item_a"], hint, plan.get("item_a_queries"), focus,
                )
                fut_b = pool.submit(
                    contextvars.copy_context().run, research_subject,
                    llm, registry, state["item_b"], hint, plan.get("item_b_queries"), focus,
                )
                a, b = fut_a.result(), fut_b.result()
            return {
                "search_results": {"item_a": a.sources, "item_b": b.sources},
                "tool_trace": a.trace + b.trace,
            }

    def guard_sources(state: AgentState) -> dict:
        # Defense in depth: tools already filter, this re-checks the final set.
        with span("guard_sources"):
            cleaned, _ = guard_search_results(state["search_results"], llm=llm)
            if not all(cleaned.values()):
                return _fail("search", "No usable sources were found for the request")
            return {"search_results": cleaned}

    def analyze(state: AgentState) -> dict:
        with span("analysis"):
            result = analysis_agent.run(
                mode=state["mode"],
                search_results=state["search_results"],
                topic=state.get("topic"),
                item_a=state.get("item_a"),
                item_b=state.get("item_b"),
                depth=state.get("depth", "short"),
                focus_points=(state.get("plan") or {}).get("focus_points"),
            )
            if not result.success:
                return _fail("analysis", result.error)
            return {"analysis": result.data}

    def guard_output_node(state: AgentState) -> dict:
        with span("guard_output"):
            return {"analysis": guard_output(state["analysis"])}

    def report(state: AgentState) -> dict:
        with span("report"):
            result = report_agent.run(
                mode=state["mode"],
                analysis_output=state["analysis"],
                topic=state.get("topic"),
                item_a=state.get("item_a"),
                item_b=state.get("item_b"),
            )
            if not result.success:
                return _fail("report", result.error)
            return {"report": result.data}

    nodes: list[tuple[str, Any]] = [
        ("guard_input", guard_input),
        ("plan", plan),
        ("research", research),
        ("guard_sources", guard_sources),
        ("analyze", analyze),
        ("guard_output", guard_output_node),
        ("report", report),
    ]

    graph = StateGraph(AgentState)
    for name, fn in nodes:
        graph.add_node(name, fn)
    graph.set_entry_point(nodes[0][0])

    def route(state: AgentState) -> str:
        return "end" if state.get("error") else "continue"

    for (name, _), (next_name, _) in zip(nodes, nodes[1:]):
        graph.add_conditional_edges(name, route, {"continue": next_name, "end": END})
    graph.add_edge(nodes[-1][0], END)

    return graph.compile()
