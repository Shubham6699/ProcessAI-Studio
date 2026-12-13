"""Deterministic graph and evidence validation.

Passing these checks means the graph is structurally well formed and its
quotes exist in the sources. It does NOT prove the process is correct or
sound; that still needs human review.
"""

from __future__ import annotations

from collections import Counter, deque

from .schema import EvidenceStatus, NodeType, ProcessGraph, SourceBlock

ERROR, WARNING, INFO = "error", "warning", "info"


def _f(severity: str, code: str, message: str, ids: list[str] | None = None) -> dict:
    return {"severity": severity, "code": code, "message": message, "element_ids": ids or []}


def _reach(start_ids: list[str], adj: dict[str, list[str]]) -> set[str]:
    seen, q = set(start_ids), deque(start_ids)
    while q:
        for nxt in adj.get(q.popleft(), []):
            if nxt not in seen:
                seen.add(nxt)
                q.append(nxt)
    return seen


def validate_graph(g: ProcessGraph, blocks: dict[str, SourceBlock] | None = None) -> list[dict]:
    out: list[dict] = []
    if not g.nodes:
        return [_f(ERROR, "empty_graph", "No process elements were extracted.")]

    node_ids = [n.id for n in g.nodes]
    for nid, c in Counter(node_ids).items():
        if c > 1:
            out.append(_f(ERROR, "duplicate_node_id", f"Node id '{nid}' is used {c} times.", [nid]))
    for eid, c in Counter(e.id for e in g.edges).items():
        if c > 1:
            out.append(_f(ERROR, "duplicate_edge_id", f"Edge id '{eid}' is used {c} times.", [eid]))
    nm = g.node_map()
    for e in g.edges:
        for end in (e.source, e.target):
            if end not in nm:
                out.append(_f(ERROR, "dangling_edge", f"Edge {e.id} refers to missing node '{end}'.", [e.id]))

    valid_edges = [e for e in g.edges if e.source in nm and e.target in nm]
    succ: dict[str, list[str]] = {}
    pred: dict[str, list[str]] = {}
    for e in valid_edges:
        succ.setdefault(e.source, []).append(e.target)
        pred.setdefault(e.target, []).append(e.source)

    starts = [n.id for n in g.nodes if n.type == NodeType.START]
    ends = [n.id for n in g.nodes if n.type == NodeType.END]
    if not starts:
        out.append(_f(ERROR, "no_start", "The process has no start node."))
    if len(starts) > 1:
        out.append(_f(WARNING, "multiple_starts", f"The process has {len(starts)} start nodes.", starts))
    if not ends:
        out.append(_f(ERROR, "no_end", "The process has no end node."))
    for s in starts:
        if pred.get(s):
            out.append(_f(WARNING, "start_has_incoming", f"Start node '{nm[s].label}' has incoming edges.", [s]))
    for t in ends:
        if succ.get(t):
            out.append(_f(ERROR, "end_has_outgoing", f"End node '{nm[t].label}' has outgoing edges.", [t]))

    if starts:
        reach = _reach(starts, succ)
        unreachable = [n for n in node_ids if n not in reach]
        if unreachable:
            out.append(_f(ERROR, "unreachable", "Not reachable from start: " +
                          ", ".join(f"'{nm[i].label}'" for i in unreachable[:6]), unreachable))
    if ends:
        coreach = _reach(ends, pred)
        stuck = [n for n in node_ids if n not in coreach]
        if stuck:
            out.append(_f(ERROR, "no_path_to_end", "Cannot reach an end: " +
                          ", ".join(f"'{nm[i].label}'" for i in stuck[:6]), stuck))

    for n in g.nodes:
        outs = [e for e in valid_edges if e.source == n.id]
        ins = [e for e in valid_edges if e.target == n.id]
        if n.type == NodeType.DECISION:
            if len(outs) < 2:
                out.append(_f(WARNING, "decision_single_branch", f"Decision '{n.label}' has {len(outs)} outgoing branch(es).", [n.id]))
            missing = [e.id for e in outs if not e.condition]
            if missing and len(outs) > 1:
                out.append(_f(WARNING, "branch_without_condition", f"Decision '{n.label}' has branches without a condition.", missing))
        elif n.type == NodeType.PARALLEL_SPLIT and len(outs) < 2:
            out.append(_f(WARNING, "parallel_split_single", f"Parallel split '{n.label}' has fewer than 2 branches.", [n.id]))
        elif n.type == NodeType.PARALLEL_JOIN and len(ins) < 2:
            out.append(_f(WARNING, "parallel_join_single", f"Parallel join '{n.label}' has fewer than 2 inputs.", [n.id]))
        elif n.type in (NodeType.TASK, NodeType.SUBPROCESS) and len(outs) > 1:
            out.append(_f(WARNING, "implicit_branching", f"Activity '{n.label}' has {len(outs)} outgoing edges but is not a "
                          "decision or parallel split; the branching semantics are ambiguous.", [n.id]))

    for e in valid_edges:
        if e.source == e.target:
            out.append(_f(WARNING, "self_loop", f"'{nm[e.source].label}' loops to itself.", [e.id]))

    # evidence checks
    blocks = blocks or {}
    visual: list[str] = []
    for el in [*g.nodes, *g.edges]:
        label = getattr(el, "label", None) or f"edge {el.id}"
        for ev in el.evidence:
            if blocks and ev.block_id not in blocks:
                out.append(_f(ERROR, "unknown_evidence_block", f"'{label}' cites unknown source block '{ev.block_id}'.", [el.id]))
            elif blocks and not ev.verified and blocks[ev.block_id].kind in ("image", "ocr"):
                visual.append(el.id)
            elif blocks and not ev.verified:
                out.append(_f(WARNING, "quote_not_found", f"Quote for '{label}' was not found in {ev.block_id}: \"{ev.quote[:80]}\"", [el.id]))
        if el.evidence_status == EvidenceStatus.UNKNOWN and not el.evidence and g.mode == "reconstruct":
            out.append(_f(WARNING, "missing_evidence", f"'{label}' has no source evidence.", [el.id]))
        if el.evidence_status == EvidenceStatus.CONFLICTING:
            out.append(_f(WARNING, "conflicting_evidence", f"Sources disagree about '{label}'.", [el.id]))

    if visual:
        ids = list(dict.fromkeys(visual))
        out.append(_f(INFO, "visual_evidence_unverified", f"{len(ids)} element(s) were read from an image or drawing "
                      "(OCR / geometry). Check them against the original before approving.", ids))
    if g.open_questions:
        out.append(_f(INFO, "open_questions", f"{len(g.open_questions)} open question(s) need a human answer."))
    return out


def has_errors(findings: list[dict]) -> bool:
    return any(f["severity"] == ERROR for f in findings)


def bpmn_blockers(g: ProcessGraph, findings: list[dict]) -> list[str]:
    """Reasons why BPMN export would be misleading for this graph (empty list = OK)."""
    reasons = [f["message"] for f in findings if f["severity"] == ERROR]
    reasons += [f["message"] for f in findings if f["code"] == "implicit_branching"]
    return reasons
