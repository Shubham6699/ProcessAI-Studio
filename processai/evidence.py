"""Deterministic evidence verification.

A quote is *verified* only when its normalized text occurs in the cited source
block. This proves existence of the quote, not semantic entailment, and
visual (image) evidence always stays unverified until a human checks it.
"""

from __future__ import annotations

import re
import unicodedata

from .schema import EvidenceStatus, NodeType, ProcessGraph, SourceBlock

_TRANS = str.maketrans({"‘": "'", "’": "'", "“": '"', "”": '"', "–": "-", "—": "-",
                        "•": "", " ": " ", "…": "..."})
STRUCTURAL = {NodeType.START, NodeType.END, NodeType.MERGE, NodeType.PARALLEL_JOIN}


def normalize(text: str) -> str:
    text = unicodedata.normalize("NFKC", text).translate(_TRANS).lower()
    text = re.sub(r"[^\w\s'\"%/.-]", " ", text)
    return " ".join(text.split()).strip(" .")


def quote_in_block(quote: str, block: SourceBlock) -> bool:
    q = normalize(quote)
    return bool(q) and len(q) >= 3 and q in normalize(block.text)


def verify_graph(graph: ProcessGraph, blocks: dict[str, SourceBlock]) -> ProcessGraph:
    """Mark evidence verified/unverified and recompute evidence_status for every node and edge."""
    g = graph.model_copy(deep=True)
    for el in [*g.nodes, *g.edges]:
        any_ok = False
        for ev in el.evidence:
            blk = blocks.get(ev.block_id)
            ev.locator = blk.locator if blk else ev.locator
            ev.verified = bool(blk and blk.kind not in ("image", "ocr") and quote_in_block(ev.quote, blk))
            any_ok = any_ok or ev.verified
        if el.evidence_status == EvidenceStatus.CONFLICTING:
            continue
        if el.evidence_status == EvidenceStatus.PROPOSED and hasattr(el, "source") and not any_ok:
            continue  # assumed connection stays a proposal until a person confirms it
        if any_ok:
            el.evidence_status = EvidenceStatus.SUPPORTED
        elif not el.evidence:
            is_struct = getattr(el, "type", None) in STRUCTURAL
            if is_struct or _structural_edge(g, el):
                el.evidence_status = EvidenceStatus.DERIVED
            elif g.mode == "propose":
                el.evidence_status = EvidenceStatus.PROPOSED
            else:
                el.evidence_status = EvidenceStatus.UNKNOWN
        else:
            el.evidence_status = EvidenceStatus.UNKNOWN
    return g


def _structural_edge(g: ProcessGraph, el) -> bool:
    """Edges into/out of start/end/merge nodes or following explicit step order carry no separate quote."""
    if not hasattr(el, "source"):
        return False
    nm = g.node_map()
    s, t = nm.get(el.source), nm.get(el.target)
    if not s or not t:
        return False
    if s.type in STRUCTURAL or t.type in STRUCTURAL:
        return True
    # sequence between two supported elements (e.g. consecutive numbered steps)
    return bool(s.evidence and t.evidence and any(e.verified for e in s.evidence) and any(e.verified for e in t.evidence))


def coverage(graph: ProcessGraph, blocks: list[SourceBlock]) -> dict:
    cited = {ev.block_id for el in [*graph.nodes, *graph.edges] for ev in el.evidence if ev.verified}
    cited_any = {ev.block_id for el in [*graph.nodes, *graph.edges] for ev in el.evidence}
    rows = []
    for b in blocks:
        status = "cited" if b.id in cited else ("cited (unverified)" if b.id in cited_any else "not cited")
        rows.append({"block_id": b.id, "source_id": b.source_id, "locator": b.locator, "kind": b.kind, "status": status})
    n = len(blocks) or 1
    return {"blocks": rows, "cited_ratio": round(len([r for r in rows if r["status"] == "cited"]) / n, 3)}
