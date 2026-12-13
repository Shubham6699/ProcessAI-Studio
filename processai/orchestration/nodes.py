"""Bounded execution steps of the LangGraph pipeline.

Deterministic code does parsing, chunking, merging, validation and export.
The model is only called inside `extract_section` and `repair_graph`, both
with hard limits.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone

from langchain_core.runnables import RunnableConfig
from langgraph.types import Command, interrupt

from ..compact import PROMPT_VERSION, Chunk, extraction_to_graph, make_chunks, render_blocks
from ..evidence import coverage, verify_graph
from ..exporters.bpmn import to_bpmn_xml
from ..exporters.bpmn_image import to_bpmn_pdf, to_bpmn_png, to_bpmn_svg
from ..exporters.report import evidence_report
from ..flowcheck import flow_check
from ..ingest import IngestError, IngestResult, ingest_files
from ..merge import merge_graphs, normalize_structure
from ..provider import Provider, ProviderError
from ..render import RenderError, render, to_dot
from ..schema import ProcessGraph, ReviewRecord, ReviewStatus
from ..validate import bpmn_blockers, has_errors, validate_graph
from .state import STORE, ProcessJobState

MAX_REPAIRS = 2
MAX_CHUNKS = 12


def _provider(config: RunnableConfig) -> Provider:
    return config["configurable"]["provider"]


def _ingest(state: ProcessJobState) -> IngestResult:
    return STORE.get(state["job_id"], "ingest")


def _err(state, stage: str, msg: str) -> list[dict]:
    return [*state.get("errors", []), {"stage": stage, "message": msg}]


def _progress(state, msg: str) -> list[str]:
    return [*state.get("progress", []), msg]


# ---- nodes --------------------------------------------------------------------

def parse_sources(state: ProcessJobState) -> dict:
    files = STORE.get(state["job_id"], "files") or []
    try:
        res = ingest_files(files)
    except IngestError as exc:
        return {"errors": _err(state, "parse_sources", str(exc)), "progress": _progress(state, "Parsing failed")}
    STORE.put(state["job_id"], "ingest", res)
    STORE.put(state["job_id"], "files", None)  # raw upload bytes are no longer needed: free memory
    return {
        "source_manifest": [s.model_dump() for s in res.sources],
        "ingest_warnings": res.warnings,
        "progress": _progress(state, f"Parsed {len(res.sources)} file(s) into {len(res.blocks)} source blocks"),
    }


def plan_task(state: ProcessJobState, config: RunnableConfig) -> dict:
    res = _ingest(state)
    prov = _provider(config)
    if prov.is_llm:
        chunks = make_chunks(res.blocks, max_chars=getattr(prov, "chunk_chars", 24_000))
    else:  # the rule engine reads everything at once
        chunks = [Chunk(id="C1", block_ids=[b.id for b in res.blocks],
                        image_block_ids=[b.id for b in res.blocks if b.kind == "image"])]
    rows = [{"id": c.id, "block_ids": c.block_ids, "image_block_ids": c.image_block_ids, "status": "pending"} for c in chunks]
    errors = state.get("errors", [])
    for r in rows[MAX_CHUNKS:]:
        r["status"] = "excluded: chunk budget reached"
    if len(rows) > MAX_CHUNKS:
        errors = _err(state, "plan_task", f"Input needs {len(rows)} sections; only {MAX_CHUNKS} are processed in this deployment.")
    return {"chunks": rows, "chunk_index": 0, "partial_graphs": [], "errors": errors,
            "progress": _progress(state, f"Planned {min(len(rows), MAX_CHUNKS)} section(s) for extraction ({prov.name})")}


def extract_section(state: ProcessJobState, config: RunnableConfig) -> dict:
    res = _ingest(state)
    prov = _provider(config)
    bm = res.block_map()
    filenames = {s.id: s.filename for s in res.sources}
    i = state["chunk_index"]
    chunks = [dict(c) for c in state["chunks"]]
    chunk = chunks[i]
    blocks = [bm[b] for b in chunk["block_ids"]]
    images = [(b, res.images[b], bm[b].image_mime) for b in chunk["image_block_ids"] if b in res.images]
    partials = list(state.get("partial_graphs", []))
    existing = merge_graphs([ProcessGraph.model_validate(p) for p in partials]).nodes if partials else []
    errors = state.get("errors", [])
    try:
        x = prov.extract(task=state.get("task", ""), mode=state.get("mode", "reconstruct"),
                         blocks_text=render_blocks(blocks, filenames), images=images, existing=existing,
                         chunk_no=i + 1, n_chunks=len([c for c in chunks if not c["status"].startswith("excluded")]),
                         raw_blocks=blocks)
        g = extraction_to_graph(x, bm, prefix=chunk["id"] if len(chunks) > 1 else "", keep_ids={n.id for n in existing})
        partials.append(g.model_dump(mode="json"))
        chunk["status"] = "processed"
        msg = f"Section {i + 1}/{len(chunks)}: {len(g.nodes)} elements, {len(g.edges)} relations"
    except ProviderError as exc:
        chunk["status"] = f"unresolved: {exc}"
        errors = _err(state, "extract_section", f"{chunk['id']}: {exc}")
        msg = f"Section {i + 1}/{len(chunks)} failed: {exc}"
    chunks[i] = chunk
    return {"chunks": chunks, "chunk_index": i + 1, "partial_graphs": partials, "errors": errors,
            "progress": _progress(state, msg)}


def merge_graph(state: ProcessJobState, config: RunnableConfig) -> dict:
    parts = [ProcessGraph.model_validate(p) for p in state.get("partial_graphs", [])]
    if not parts:
        return {"errors": _err(state, "merge_graph", "No section could be extracted."), "progress": _progress(state, "Nothing to merge")}
    g = normalize_structure(merge_graphs(parts, mode=state.get("mode", "reconstruct")))
    g.mode = state.get("mode", "reconstruct")
    prov = _provider(config)
    g.provenance = {**prov.describe(), "prompt_version": PROMPT_VERSION, "generated_at": datetime.now(timezone.utc).isoformat(timespec="seconds")}
    return {"graph": g.model_dump(mode="json"), "repair_attempts": 0,
            "progress": _progress(state, f"Merged into {len(g.nodes)} nodes and {len(g.edges)} edges")}


def validate(state: ProcessJobState) -> dict:
    res = _ingest(state)
    bm = res.block_map()
    g = verify_graph(ProcessGraph.model_validate(state["graph"]), bm)
    findings = validate_graph(g, bm)
    n_err = sum(f["severity"] == "error" for f in findings)
    n_warn = sum(f["severity"] == "warning" for f in findings)
    return {"graph": g.model_dump(mode="json"), "validation_findings": findings, "coverage": coverage(g, res.blocks),
            "bpmn_blockers": bpmn_blockers(g, findings),
            "progress": _progress(state, f"Validated: {n_err} error(s), {n_warn} warning(s)")}


def repair_graph(state: ProcessJobState, config: RunnableConfig) -> dict:
    """Validation-feedback self-correction (bounded), as in ProMoAI-style generation loops."""
    res = _ingest(state)
    prov = _provider(config)
    bm = res.block_map()
    filenames = {s.id: s.filename for s in res.sources}
    g = ProcessGraph.model_validate(state["graph"])
    findings = [f for f in state["validation_findings"] if f["severity"] in ("error", "warning")][:30]
    images = [(b.id, res.images[b.id], b.image_mime) for b in res.blocks if b.id in res.images][:4]
    attempts = state.get("repair_attempts", 0) + 1
    try:
        x = prov.repair(graph=g, findings=findings, blocks_text=render_blocks(res.blocks, filenames), task=state.get("task", ""), images=images)
    except ProviderError as exc:
        return {"repair_attempts": MAX_REPAIRS, "errors": _err(state, "repair_graph", str(exc)),
                "progress": _progress(state, f"Repair attempt {attempts} failed")}
    if x is None:
        return {"repair_attempts": MAX_REPAIRS, "progress": _progress(state, "No automatic repair available")}
    fixed = normalize_structure(extraction_to_graph(x, bm))
    fixed.mode, fixed.provenance, fixed.revision = g.mode, {**g.provenance, "repairs": attempts}, g.revision
    return {"graph": fixed.model_dump(mode="json"), "repair_attempts": attempts,
            "progress": _progress(state, f"Repair attempt {attempts}: model revised the graph")}


def audit_semantics(state: ProcessJobState, config: RunnableConfig) -> dict:
    """Bounded AI audit (one call) of the final flow against the sources. Advisory: never approves anything."""
    prov = _provider(config)
    res = _ingest(state)
    filenames = {s.id: s.filename for s in res.sources}
    g = ProcessGraph.model_validate(state["graph"])
    images = [(b.id, res.images[b.id], b.image_mime) for b in res.blocks if b.id in res.images][:4]
    try:
        audit = prov.audit(graph=g, blocks_text=render_blocks(res.blocks, filenames), images=images)
    except ProviderError as exc:
        return {"semantic_audit": None, "errors": _err(state, "audit_semantics", str(exc)),
                "progress": _progress(state, "Semantic audit unavailable")}
    if audit is None:
        return {"semantic_audit": None}
    return {"semantic_audit": audit, "progress": _progress(state, f"Semantic audit: {audit['verdict']}")}


def render_export(state: ProcessJobState) -> dict:
    g = ProcessGraph.model_validate(state["graph"])
    res = _ingest(state)
    exports: dict[str, bytes] = {}
    errors = state.get("errors", [])
    fc = flow_check(g, state.get("validation_findings", []), state.get("semantic_audit"))
    try:
        dot = to_dot(g, flow=fc)
        exports["dot"] = dot.encode()
        exports["pdf"] = render(dot, "pdf")
        exports["svg"] = render(dot, "svg")
        exports["png"] = render(dot, "png")
    except RenderError as exc:
        errors = _err(state, "render_export", str(exc))
    exports["json"] = json.dumps(g.model_dump(mode="json"), indent=2, ensure_ascii=False).encode()
    exports["report_md"] = evidence_report(g, res.sources, state.get("validation_findings", []), state.get("coverage"), flow=fc).encode()
    if g.nodes:  # always offered; the app shows bpmn_blockers next to it as "check these points"
        try:
            exports["bpmn"] = to_bpmn_xml(g)
            exports["bpmn_svg"] = to_bpmn_svg(g)
            exports["bpmn_png"] = to_bpmn_png(g)
            exports["bpmn_pdf"] = to_bpmn_pdf(g)
        except Exception as exc:  # layout or conversion problem must not kill other exports
            errors = _err(state, "render_export", f"BPMN export failed: {exc.__class__.__name__}")
    STORE.put(state["job_id"], f"exports_rev{g.revision}_{g.review_status.value}", exports)
    STORE.put(state["job_id"], "exports", exports)
    return {"exports": sorted(exports), "errors": errors, "review_status": g.review_status.value, "flow_check": fc,
            "progress": _progress(state, f"Flow check: {fc['verdict']}. Exported {', '.join(sorted(exports))} ({g.review_status.value})")}


def review_gate(state: ProcessJobState) -> Command:
    """Human-in-the-loop checkpoint. Never approves automatically."""
    if not state.get("interactive"):
        return Command(goto="__end__")
    decision = interrupt({
        "graph": state["graph"],
        "findings": state.get("validation_findings", []),
        "question": "Approve this revision, submit an edited graph, or reject it.",
    })
    g = ProcessGraph.model_validate(state["graph"])
    clean = [e for e in state.get("errors", []) if e["stage"] != "review_gate"]  # old review messages are resolved
    state = {**state, "errors": clean}
    action = (decision or {}).get("action", "")
    reviewer = str((decision or {}).get("reviewer") or "anonymous")[:80]
    comment = str((decision or {}).get("comment") or "")[:500]
    if action == "edit":
        try:
            edited = ProcessGraph.model_validate(decision["graph"])
        except Exception as exc:
            return Command(goto="review_gate", update={"errors": _err(state, "review_gate", f"Edited graph is invalid: {exc}")})
        edited.revision = g.revision + 1
        edited.review_status = ReviewStatus.DRAFT  # any change invalidates approval
        edited.review_history = [*g.review_history, ReviewRecord(revision=g.revision, decision=ReviewStatus.NEEDS_CLARIFICATION, reviewer=reviewer, comment=comment or "edited")]
        return Command(goto="validate", update={"errors": clean, "graph": edited.model_dump(mode="json"), "repair_attempts": MAX_REPAIRS, "progress": _progress(state, f"Reviewer edited graph -> revision {edited.revision}")})
    fc = state.get("flow_check") or {}
    if action == "approve":
        if not reviewer.strip() or reviewer == "anonymous":
            return Command(goto="review_gate", update={"errors": _err(state, "review_gate", "Approval needs a reviewer name.")})
        if has_errors(state.get("validation_findings", [])):
            return Command(goto="review_gate", update={"errors": _err(state, "review_gate", "Cannot approve a revision with validation errors. Edit it first.")})
        if fc.get("verdict") == "NO" and not comment.strip():
            return Command(goto="review_gate", update={"errors": _err(state, "review_gate",
                           "The flow check says NO: add a comment explaining why you approve anyway.")})
        visual = fc.get("verdict") == "NEEDS VISUAL CHECK"
        if visual and not (decision or {}).get("visual_confirmed"):
            return Command(goto="review_gate", update={"errors": _err(state, "review_gate",
                           "Parts of this flow were read from an image: confirm you compared the chart with the source image.")})
        g.review_status = ReviewStatus.APPROVED
        note = f"[flow check {fc.get('verdict', '?')}{', compared with source image' if visual else ''}] {comment}".strip()
        g.review_history.append(ReviewRecord(revision=g.revision, decision=ReviewStatus.APPROVED, reviewer=reviewer, comment=note))
        return Command(goto="finalize", update={"errors": clean, "graph": g.model_dump(mode="json"), "progress": _progress(state, f"Approved by {reviewer}")})
    if action == "request_changes":
        g.review_status = ReviewStatus.NEEDS_CLARIFICATION
        g.review_history.append(ReviewRecord(revision=g.revision, decision=ReviewStatus.NEEDS_CLARIFICATION, reviewer=reviewer,
                                             comment=comment or "changes requested"))
        return Command(goto="render_export", update={"errors": clean, "graph": g.model_dump(mode="json"),
                                                     "progress": _progress(state, f"Changes requested by {reviewer}")})
    if action == "reject":
        g.review_status = ReviewStatus.REJECTED
        g.review_history.append(ReviewRecord(revision=g.revision, decision=ReviewStatus.REJECTED, reviewer=reviewer, comment=comment))
        return Command(goto="finalize", update={"errors": clean, "graph": g.model_dump(mode="json"), "progress": _progress(state, f"Rejected by {reviewer}")})
    return Command(goto="review_gate")


# routing helpers --------------------------------------------------------------

def after_parse(state: ProcessJobState) -> str:
    return "plan_task" if state.get("source_manifest") and not any(e["stage"] == "parse_sources" for e in state.get("errors", [])) else "__end__"


def after_extract(state: ProcessJobState) -> str:
    i = state["chunk_index"]
    chunks = state["chunks"]
    if i < len(chunks) and not chunks[i]["status"].startswith("excluded"):
        return "extract_section"
    return "merge_graph"


def after_merge(state: ProcessJobState) -> str:
    return "validate" if state.get("graph") else "__end__"


def after_validate(state: ProcessJobState, config: RunnableConfig) -> str:
    prov = _provider(config)
    if has_errors(state.get("validation_findings", [])) and prov.supports_repair and state.get("repair_attempts", 0) < MAX_REPAIRS:
        return "repair_graph"
    if prov.is_llm and getattr(prov, "audit_enabled", False) and state.get("graph", {}).get("nodes"):
        return "audit_semantics"
    return "render_export"
