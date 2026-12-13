"""LangGraph wiring for the ProcessAI pipeline.

parse_sources -> plan_task -> extract_section (loop per section) -> merge_graph
-> validate <-> repair_graph (bounded) -> audit_semantics (AI engines only)
-> render_export (draft, with final YES/NO flow check)
-> review_gate (human interrupt) -> validate (after edits) | finalize (approved)
"""

from __future__ import annotations

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.graph import END, START, StateGraph

from . import nodes as N
from .state import ProcessJobState


def finalize(state: ProcessJobState) -> dict:
    return N.render_export(state)


def build_graph(checkpointer=None):
    g = StateGraph(ProcessJobState)
    g.add_node("parse_sources", N.parse_sources)
    g.add_node("plan_task", N.plan_task)
    g.add_node("extract_section", N.extract_section)
    g.add_node("merge_graph", N.merge_graph)
    g.add_node("validate", N.validate)
    g.add_node("repair_graph", N.repair_graph)
    g.add_node("audit_semantics", N.audit_semantics)
    g.add_node("render_export", N.render_export)
    g.add_node("review_gate", N.review_gate, destinations=("validate", "finalize", "review_gate", "render_export", END))
    g.add_node("finalize", finalize)

    g.add_edge(START, "parse_sources")
    g.add_conditional_edges("parse_sources", N.after_parse, {"plan_task": "plan_task", "__end__": END})
    g.add_edge("plan_task", "extract_section")
    g.add_conditional_edges("extract_section", N.after_extract, {"extract_section": "extract_section", "merge_graph": "merge_graph"})
    g.add_conditional_edges("merge_graph", N.after_merge, {"validate": "validate", "__end__": END})
    g.add_conditional_edges("validate", N.after_validate, {"repair_graph": "repair_graph", "audit_semantics": "audit_semantics",
                                                          "render_export": "render_export"})
    g.add_edge("audit_semantics", "render_export")
    g.add_edge("repair_graph", "validate")
    g.add_edge("render_export", "review_gate")
    g.add_edge("finalize", END)
    return g.compile(checkpointer=checkpointer or InMemorySaver())
