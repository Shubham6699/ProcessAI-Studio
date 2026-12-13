"""Final flow check: a single YES / NO / NEEDS VISUAL CHECK verdict with reasons.

NEEDS VISUAL CHECK means every check passed except that some steps or arrows were
read from an image or drawing (OCR / geometry), which cannot be verified as text.
A person resolves it by comparing the chart with the source image and approving.

YES means the flow is *consistent with the sources* by every automatic test
below (and, when an AI engine is used, its semantic audit found no problem).
It does not prove the real process is correct; that is what human review is for.
"""

from __future__ import annotations

from .schema import EvidenceStatus, NodeType, ProcessGraph

STEP_TYPES = (NodeType.TASK, NodeType.DECISION, NodeType.SUBPROCESS)


YES, NO, VISUAL = "YES", "NO", "NEEDS VISUAL CHECK"


def _check(name: str, passed: bool, detail: str, status: str | None = None) -> dict:
    """status: pass | fail | visual (only image-read evidence is missing) | confirmed (visual check done by a person)."""
    status = status or ("pass" if passed else "fail")
    return {"name": name, "passed": status != "fail", "status": status, "detail": detail}


def _visual_approver(g: ProcessGraph) -> str | None:
    if g.review_status.value != "approved":
        return None
    rec = next((r for r in reversed(g.review_history) if r.revision == g.revision and r.decision.value == "approved"), None)
    return rec.reviewer if rec else "a reviewer"


def flow_check(g: ProcessGraph, findings: list[dict], audit: dict | None = None) -> dict:
    codes: dict[str, list[dict]] = {}
    for f in findings:
        codes.setdefault(f["code"], []).append(f)
    nm = g.node_map()
    steps = [n for n in g.nodes if n.type in STEP_TYPES]
    checks = []

    checks.append(_check("Process found", len(steps) >= 1,
                         f"{len(steps)} step(s) and decision(s) extracted." if steps else "No steps were extracted."))

    struct_codes = ["no_start", "no_end", "dangling_edge", "duplicate_node_id", "duplicate_edge_id", "end_has_outgoing", "empty_graph"]
    bad = [f["message"] for c in struct_codes for f in codes.get(c, [])]
    checks.append(_check("Well-formed structure", not bad, "Start, end and all connections are valid." if not bad else " ".join(bad[:3])))

    bad = [f["message"] for c in ("unreachable", "no_path_to_end") for f in codes.get(c, [])]
    checks.append(_check("Every step is on a path from start to end", not bad,
                         "All steps are reachable and can finish." if not bad else " ".join(bad[:2])))

    bad = [f["message"] for c in ("decision_single_branch", "branch_without_condition", "implicit_branching",
                                  "parallel_split_single", "parallel_join_single") for f in codes.get(c, [])]
    checks.append(_check("Decisions have clear, labelled branches", not bad,
                         "Every branch point is an explicit decision with conditions." if not bad else " ".join(bad[:2])))

    ok_status = (EvidenceStatus.SUPPORTED, EvidenceStatus.DERIVED, EvidenceStatus.CONFLICTING)  # conflicts: own check
    visual_ids = {i for f in codes.get("visual_evidence_unverified", []) for i in f.get("element_ids", [])}
    weak_nodes = [n for n in steps if n.evidence_status not in ok_status]
    seen = [n for n in weak_nodes if n.id in visual_ids]
    hard = [n for n in weak_nodes if n.id not in visual_ids]
    if hard:
        detail = f"{len(hard)} step(s) not verified against source text: " + ", ".join(f"'{n.label[:40]}'" for n in hard[:3])
        if seen:
            detail += f" (plus {len(seen)} read from an image)"
        checks.append(_check("Steps are evidence-backed", False, detail))
    elif seen:
        checks.append(_check("Steps are evidence-backed", True, f"{len(seen)} step(s) were read from an image or drawing and "
                             "cannot be text-verified. Compare them with the source image.", "visual"))
    else:
        checks.append(_check("Steps are evidence-backed", True, "Every step is backed by a verified quote from the sources."))

    def structural(e) -> bool:  # Start -> first step and last step -> End follow from the structure itself
        return (e.source in nm and nm[e.source].type == NodeType.START) or (e.target in nm and nm[e.target].type == NodeType.END)

    weak_edges = [e for e in g.edges if e.evidence_status not in ok_status and not structural(e)]
    seen_e = [e for e in weak_edges if e.id in visual_ids]
    hard_e = [e for e in weak_edges if e.id not in visual_ids]
    lbl = lambda i: nm[i].label[:30] if i in nm else i  # noqa: E731
    if hard_e:
        proposed = [e for e in hard_e if e.evidence_status == EvidenceStatus.PROPOSED]
        detail = f"{len(hard_e)} arrow(s) not confirmed by the sources"
        if proposed:
            detail += f" ({len(proposed)} assumed order)"
        detail += f", e.g. '{lbl(hard_e[0].source)}' -> '{lbl(hard_e[0].target)}'"
        checks.append(_check("Arrows are evidence-backed", False, detail))
    elif seen_e:
        checks.append(_check("Arrows are evidence-backed", True, f"{len(seen_e)} arrow(s) were read from an image or drawing. "
                             "Compare their direction with the source image.", "visual"))
    else:
        checks.append(_check("Arrows are evidence-backed", True,
                             "Every arrow is stated in the sources or follows from their structure (start and end arrows are structural)."))

    bad = [f["message"] for f in codes.get("conflicting_evidence", [])]
    checks.append(_check("No conflicting sources", not bad, "No contradictions detected." if not bad else " ".join(bad[:2])))

    if audit is not None:
        ok = str(audit.get("verdict", "")).lower() == "yes"
        issues = [str(i) for i in audit.get("issues", [])][:5]
        checks.append(_check("AI semantic audit", ok, "The model found the flow consistent with the sources."
                             if ok else "; ".join(issues) or "The model reported problems."))

    failed = [c for c in checks if c["status"] == "fail"]
    visual = [c for c in checks if c["status"] == "visual"]
    approver = _visual_approver(g) if visual and not failed else None
    if approver:
        for c in visual:
            c["status"] = "confirmed"
            c["detail"] += f" Confirmed visually by {approver}."
    notes = []
    if g.open_questions:
        notes.append(f"{len(g.open_questions)} open question(s) remain for a reviewer.")
    if g.review_status.value != "approved":
        notes.append("Not yet approved by a person.")
    if failed:
        verdict, summary = NO, f"The flow is not confirmed: {len(failed)} check(s) failed."
    elif visual and not approver:
        verdict = VISUAL
        summary = ("Structure and all other checks pass. Some steps or arrows were read from an image, so a person must "
                   "compare the chart with the source image and approve it.")
    elif visual:
        verdict, summary = YES, f"The flow is consistent with the sources; the image-read parts were confirmed by {approver}."
    else:
        verdict, summary = YES, "The flow is consistent with the sources: all automatic checks passed."
    return {"verdict": verdict, "summary": summary, "checks": checks, "notes": notes}


VERDICT_ICON = {YES: "✅", NO: "❌", VISUAL: "⚠️"}
CHECK_ICON = {"pass": "✅", "fail": "❌", "visual": "⚠️", "confirmed": "👁️"}


def verdict_line(fc: dict) -> str:
    tail = {YES: "consistent with sources", VISUAL: "compare with the source image, then approve"}.get(fc["verdict"],
                                                                                                    "not confirmed, see report")
    return f"Flow check: {fc['verdict']} - {tail}"
