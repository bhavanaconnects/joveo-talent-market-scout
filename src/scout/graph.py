"""LangGraph wiring: nodes, edges and the two routing decisions.

  START -> intake -> assess_request --(needs questions)--> ask_user [interrupt]
                          ^                                    |
                          +---- merge_answers <----------------+
           assess_request --(clear)--> plan_search --> [approve_plan (interrupt)] -->
           approve_plan --(approve)--> fetch_postings | --(invalid reply)--> approve_plan | --(reject)--> END
           fetch_postings -> filter_postings --(too few, retries left)--> broaden_search -> fetch_postings
                                              --(enough, or retries used)--> fetch_complete
           fetch_complete -> analyze_batch (one per batch, via Send) -> analyze_market -> write_brief -> END
"""
from __future__ import annotations

from typing import Any, Dict, Optional

from langchain_core.runnables import RunnableConfig
from langgraph.graph import END, START, StateGraph
from langgraph.store.base import BaseStore
from langgraph.types import Send

from scout import nodes as N
from scout.analysis.llm_skills import make_batches
from scout.memory import DEFAULT_USER
from scout.nodes import Deps
from scout.report.node import write_brief
from scout.state import ScoutState


def build_graph(deps: Deps, checkpointer: Any, store: Any = None):
    g = StateGraph(ScoutState)

    def intake_node(state: Dict[str, Any], config: RunnableConfig, *, store: Optional[BaseStore] = None) -> Dict[str, Any]:
        """LangGraph injects ``config`` and the compiled ``store`` by parameter name AND annotation:
        the annotation must be ``BaseStore`` or ``Optional[BaseStore]``, otherwise ``store`` stays None."""
        user_id = (config.get("configurable") or {}).get("user_id") or DEFAULT_USER
        return N.intake(state, deps, store if deps.settings.long_term_memory else None, user_id)

    g.add_node("intake", intake_node)
    g.add_node("assess_request", lambda s: N.assess_request(s, deps))
    g.add_node("ask_user", lambda s: N.ask_user(s, deps))
    g.add_node("merge_answers", lambda s: N.merge_answers(s, deps))
    g.add_node("plan_search", lambda s: N.plan_search(s, deps))
    g.add_node("approve_plan", lambda s: N.approve_plan(s, deps))
    g.add_node("fetch_postings", lambda s: N.fetch_postings(s, deps))
    g.add_node("filter_postings", lambda s: N.filter_postings(s, deps))
    g.add_node("broaden_search", lambda s: N.broaden_search(s, deps))
    g.add_node("fetch_complete", lambda s: N.fetch_complete(s, deps))
    g.add_node("analyze_batch", lambda s: N.analyze_batch(s, deps))
    g.add_node("analyze_market", lambda s: N.analyze_market(s, deps))
    g.add_node("write_brief", lambda s: write_brief(s, deps))

    # --- routing decision 1: clarify or skip -------------------------------
    def route_after_assess(state: Dict[str, Any]) -> str:
        if state.get("status") == "failed":
            return "end"
        return "ask_user" if state.get("needs_clarification") else "plan_search"

    # --- optional second pause ---------------------------------------------
    def route_after_plan(state: Dict[str, Any]) -> str:
        return "approve_plan" if deps.settings.require_plan_approval else "fetch_postings"

    # --- routing decision 3: what did the human decide about the plan? -----
    def route_after_approval(state: Dict[str, Any]) -> str:
        decision = state.get("plan_decision")
        if decision == "approve":
            return "fetch_postings"
        if decision == "retry":
            return "approve_plan"  # invalid reply: ask again on the same thread
        return "end"  # rejected

    # --- routing decision 2: enough postings, or broaden (max 2 retries) ---
    def route_after_filter(state: Dict[str, Any]) -> str:
        if state.get("search_sufficient") or state.get("fetch_fatal"):
            return "fetch_complete"
        if state.get("retry_count", 0) >= deps.settings.max_search_retries:
            return "fetch_complete"
        return "broaden_search"

    # --- fan out: one LLM branch per batch of postings ----------------------
    def route_batches(state: Dict[str, Any]):
        postings = state.get("postings", [])
        if not postings or not deps.settings.llm_batch_analysis:
            return "analyze_market"
        return [Send("analyze_batch", {"batch_number": i, "batch_postings": batch})
                for i, batch in enumerate(make_batches(postings, deps.settings.llm_batch_size), 1)]

    g.add_edge(START, "intake")
    g.add_edge("intake", "assess_request")
    g.add_conditional_edges("assess_request", route_after_assess,
                            {"ask_user": "ask_user", "plan_search": "plan_search", "end": END})
    g.add_edge("ask_user", "merge_answers")
    g.add_edge("merge_answers", "assess_request")  # re-check after the answers
    g.add_conditional_edges("plan_search", route_after_plan,
                            {"approve_plan": "approve_plan", "fetch_postings": "fetch_postings"})
    g.add_conditional_edges("approve_plan", route_after_approval,
                            {"fetch_postings": "fetch_postings", "approve_plan": "approve_plan", "end": END})
    g.add_edge("fetch_postings", "filter_postings")
    g.add_conditional_edges("filter_postings", route_after_filter,
                            {"broaden_search": "broaden_search", "fetch_complete": "fetch_complete"})
    g.add_edge("broaden_search", "fetch_postings")
    g.add_conditional_edges("fetch_complete", route_batches, ["analyze_batch", "analyze_market"])
    g.add_edge("analyze_batch", "analyze_market")  # runs once, after every batch
    g.add_edge("analyze_market", "write_brief")
    g.add_edge("write_brief", END)

    return g.compile(checkpointer=checkpointer, store=store)
