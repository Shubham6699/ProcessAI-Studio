"""Merge partial graphs from several chunks and normalize structure.

Deterministic. Duplicate activities are merged only when labels are near
identical and types match; uncertain relationships are flagged as open
questions instead of being silently invented.
"""

from __future__ import annotations

import re
from difflib import SequenceMatcher

from .evidence import normalize
from .schema import Edge, EvidenceStatus, Node, NodeType, OpenQuestion, ProcessGraph

SIMILARITY = 0.9
EMPTY_LABEL = "(empty in the source: no text in this box)"


def _key(label: str) -> str:
    return re.sub(r"\b(the|a|an)\b", "", normalize(label)).strip()


def _similar(a: Node, b: Node) -> bool:
    """Same step seen again (e.g. in the next section): near-identical wording, at most two words differ,
    and the same numbers ("step 4" and "step 9" are different steps)."""
    if a.type != b.type:
        return False
    ka, kb = _key(a.label), _key(b.label)
    if ka == kb:
        return True
    wa, wb = set(ka.split()), set(kb.split())
    if len(wa ^ wb) > 2 or re.findall(r"\d+", ka) != re.findall(r"\d+", kb):
        return False
    return SequenceMatcher(None, ka, kb).ratio() >= SIMILARITY


def merge_graphs(parts: list[ProcessGraph], title: str = "", mode: str = "reconstruct") -> ProcessGraph:
    out = ProcessGraph(title=title or next((p.title for p in parts if p.title), "Process"), mode=mode)
    alias: dict[str, str] = {}
    for p in parts:
        earlier = list(out.nodes)  # steps of one section are never merged with each other, only with earlier sections
        for n in p.nodes:
            if n.id in alias:
                continue
            match = None
            if n.type in (NodeType.START, NodeType.END):
                match = next((m for m in out.nodes if m.type == n.type), None)
            else:
                match = next((m for m in earlier if _similar(m, n)), None)
            existing = next((m for m in out.nodes if m.id == n.id), None)
            if match:
                alias[n.id] = match.id
                match.evidence += [e for e in n.evidence if e not in match.evidence]
                match.lane = match.lane or n.lane
            elif existing:  # same id already used by a different node
                new_id = f"{n.id}_{len(out.nodes)}"
                alias[n.id] = new_id
                out.nodes.append(n.model_copy(update={"id": new_id}))
            else:
                alias[n.id] = n.id
                out.nodes.append(n.model_copy(deep=True))
        out.open_questions += p.open_questions
    seen = set()
    for p in parts:
        for e in p.edges:
            s, t = alias.get(e.source, e.source), alias.get(e.target, e.target)
            key = (s, t, (e.condition or "").lower())
            if key in seen:
                prev = next(x for x in out.edges if (x.source, x.target, (x.condition or "").lower()) == key)
                prev.evidence += [v for v in e.evidence if v not in prev.evidence]
                continue
            seen.add(key)
            out.edges.append(e.model_copy(update={"id": f"e{len(out.edges) + 1}", "source": s, "target": t}))
    # dedupe question ids
    for i, q in enumerate(out.open_questions, start=1):
        q.id = f"q{i}"
    return out


def normalize_structure(g: ProcessGraph) -> ProcessGraph:
    """Ensure a start and end exist; drop self-duplicate edges. Added elements are DERIVED."""
    g = g.model_copy(deep=True)
    ids = {n.id for n in g.nodes}
    g.edges = [e for e in g.edges if not (e.source == e.target and e.source in ids and g.node_map()[e.source].type in (NodeType.START, NodeType.END))]
    if not g.nodes:
        return g
    for n in g.nodes:  # a box with no words stays empty, but says so, and becomes an open question
        if not any(c.isalnum() for c in n.label) and n.type not in (NodeType.START, NodeType.END):
            n.label = EMPTY_LABEL
            g.open_questions.append(OpenQuestion(id=f"q{len(g.open_questions) + 1}", related_ids=[n.id],
                question=f"Box {n.id} has no text in the source file. What happens in this step?"))
    starts = [n for n in g.nodes if n.type == NodeType.START]
    ends = [n for n in g.nodes if n.type == NodeType.END]
    has_in = {e.target for e in g.edges}
    has_out = {e.source for e in g.edges}
    if not starts:
        roots = [n for n in g.nodes if n.id not in has_in and n.type != NodeType.END]
        if roots:
            g.nodes.insert(0, Node(id="start", label="Start", type=NodeType.START, evidence_status=EvidenceStatus.DERIVED))
            for r in roots[:1]:
                g.edges.append(Edge(id=f"d{len(g.edges) + 1}", source="start", target=r.id, evidence_status=EvidenceStatus.DERIVED))
            if len(roots) > 1:
                g.open_questions.append(OpenQuestion(id=f"q{len(g.open_questions) + 1}",
                    question="Several activities have no predecessor: " + ", ".join(f"'{r.label}'" for r in roots[1:4]) +
                    ". How do they connect to the main flow?", related_ids=[r.id for r in roots[1:]]))
    if not ends:
        sinks = [n for n in g.nodes if n.id not in has_out and n.type not in (NodeType.START, NodeType.DECISION)]
        if sinks:
            g.nodes.append(Node(id="end", label="End", type=NodeType.END, evidence_status=EvidenceStatus.DERIVED))
            for s in sinks:
                g.edges.append(Edge(id=f"d{len(g.edges) + 1}", source=s.id, target="end", evidence_status=EvidenceStatus.DERIVED))
    return g
