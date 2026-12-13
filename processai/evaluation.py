"""Compare a generated graph against an independently written gold graph.

Gold format (benchmarks/gold/*.json):
{"file": "sample.pdf", "activities": ["Receive request", ...],
 "decisions": ["Under warranty?"], "edges": [["Receive request", "Under warranty?", ""], ...]}
Start/end nodes are ignored; edges through start/end are ignored.
"""

from __future__ import annotations

from difflib import SequenceMatcher

from .evidence import normalize
from .schema import NodeType, ProcessGraph

MATCH_THRESHOLD = 0.6


def _tokens(s: str) -> set[str]:
    stop = {"the", "a", "an", "to", "of", "for", "and", "is", "it", "in", "on", "with", "whether"}
    return {t for t in normalize(s).replace("?", "").split() if t not in stop}


def similarity(a: str, b: str) -> float:
    ta, tb = _tokens(a), _tokens(b)
    jac = len(ta & tb) / max(1, len(ta | tb))
    return max(jac, SequenceMatcher(None, normalize(a), normalize(b)).ratio() * 0.9)


def _prf(tp: int, n_pred: int, n_gold: int) -> dict:
    p = tp / n_pred if n_pred else 0.0
    r = tp / n_gold if n_gold else 0.0
    f = 2 * p * r / (p + r) if p + r else 0.0
    return {"precision": round(p, 3), "recall": round(r, 3), "f1": round(f, 3), "tp": tp, "pred": n_pred, "gold": n_gold}


def evaluate(pred: ProcessGraph, gold: dict) -> dict:
    gold_nodes = list(gold.get("activities", [])) + list(gold.get("decisions", []))
    pred_nodes = [n for n in pred.nodes if n.type not in (NodeType.START, NodeType.END, NodeType.MERGE, NodeType.PARALLEL_JOIN)]
    # greedy one-to-one matching by similarity
    pairs = sorted(((similarity(n.label, gl), n.id, gl) for n in pred_nodes for gl in gold_nodes), reverse=True)
    used_p, used_g, mapping = set(), set(), {}
    for s, pid, gl in pairs:
        if s < MATCH_THRESHOLD or pid in used_p or gl in used_g:
            continue
        used_p.add(pid)
        used_g.add(gl)
        mapping[pid] = gl
    node_scores = _prf(len(mapping), len(pred_nodes), len(gold_nodes))

    gold_edges = {(a, b) for a, b, *_ in gold.get("edges", [])}
    nm = pred.node_map()
    pred_edges = set()
    for e in pred.edges:
        s, t = nm.get(e.source), nm.get(e.target)
        if not s or not t or s.type in (NodeType.START, NodeType.END) or t.type in (NodeType.START, NodeType.END):
            continue
        pred_edges.add((mapping.get(e.source, f"?{e.source}"), mapping.get(e.target, f"?{e.target}")))
    edge_scores = _prf(len(pred_edges & gold_edges), len(pred_edges), len(gold_edges))
    gold_dec = set(gold.get("decisions", []))
    pred_dec = [n for n in pred_nodes if n.type == NodeType.DECISION]
    dec_tp = sum(1 for n in pred_dec if mapping.get(n.id) in gold_dec)
    dec_scores = _prf(dec_tp, len(pred_dec), len(gold_dec))
    steps = [n for n in pred_nodes if n.type in (NodeType.TASK, NodeType.DECISION)]
    cited = [n for n in steps if n.evidence]
    verified = [n for n in cited if any(e.verified for e in n.evidence)]
    evidence = {
        "coverage": round(len(cited) / len(steps), 3) if steps else 0.0,  # share of steps that cite a source
        "precision": round(len(verified) / len(cited), 3) if cited else 0.0,  # share of citations found verbatim
    }
    return {"activities": node_scores, "edges": edge_scores, "decisions": dec_scores, "evidence": evidence,
            "unmatched_gold": sorted(set(gold_nodes) - used_g)}
