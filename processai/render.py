"""Graphviz rendering: DOT source, preview and vector exports (PDF/SVG/PNG).

All labels are escaped; `dot` is invoked with an argument list (no shell) and
a timeout. The draft/approved banner is part of the diagram itself so it
travels with every exported file.
"""

from __future__ import annotations

import os
import shutil
import subprocess
import textwrap
from pathlib import Path

from .schema import EvidenceStatus, NodeType, ProcessGraph, ReviewStatus
from .textclean import clean_graph

MAX_RENDER_NODES = 400

_SHAPES = {
    NodeType.START: dict(shape="circle", style="filled", fillcolor="#D1FAE5", color="#047857", width="0.5", fixedsize="false"),
    NodeType.END: dict(shape="doublecircle", style="filled", fillcolor="#FEE2E2", color="#B91C1C", width="0.45"),
    NodeType.TASK: dict(shape="box", style="rounded,filled", fillcolor="#EFF6FF", color="#1D4ED8"),
    NodeType.SUBPROCESS: dict(shape="box", style="rounded,filled,bold", fillcolor="#EEF2FF", color="#4338CA", peripheries="2"),
    NodeType.DECISION: dict(shape="diamond", style="filled", fillcolor="#FEF3C7", color="#B45309"),
    NodeType.MERGE: dict(shape="diamond", style="filled", fillcolor="#FEF3C7", color="#B45309", width="0.4", height="0.4"),
    NodeType.PARALLEL_SPLIT: dict(shape="diamond", style="filled", fillcolor="#E0E7FF", color="#3730A3", width="0.45", height="0.45"),
    NodeType.PARALLEL_JOIN: dict(shape="diamond", style="filled", fillcolor="#E0E7FF", color="#3730A3", width="0.45", height="0.45"),
}
_STATUS_STYLE = {
    EvidenceStatus.SUPPORTED: "",
    EvidenceStatus.DERIVED: "",
    EvidenceStatus.PROPOSED: "dotted",
    EvidenceStatus.UNKNOWN: "dashed",
    EvidenceStatus.CONFLICTING: "dashed",
}


class RenderError(RuntimeError):
    pass


def q(s: str) -> str:
    """Quote a string as a DOT ID."""
    s = str(s).replace("\\", "\\\\").replace('"', '\\"').replace("\r", "").replace("\n", "\\n")
    return f'"{s}"'


def _wrap(label: str, width: int = 24) -> str:
    return "\n".join(textwrap.wrap(label, width=width, break_long_words=True)) or " "


def _flow_line(fc: dict) -> str:
    from .flowcheck import verdict_line

    return verdict_line(fc)


def _visual(el) -> bool:
    """True when all evidence comes from an image/drawing (read by OCR or geometry, not verifiable as text)."""
    return bool(el.evidence) and all(("image" in ev.locator or "drawing" in ev.locator) for ev in el.evidence)


def banner(g: ProcessGraph) -> str:
    last = g.review_history[-1] if g.review_history else None
    if g.review_status == ReviewStatus.APPROVED and last:
        return f"APPROVED by {last.reviewer} on {last.at[:10]} (revision {g.revision})"
    if g.review_status == ReviewStatus.NEEDS_CLARIFICATION and last:
        return f"CHANGES REQUESTED by {last.reviewer} on {last.at[:10]} (revision {g.revision}) - draft"
    if g.review_status == ReviewStatus.REJECTED and last:
        return f"REJECTED by {last.reviewer} on {last.at[:10]} (revision {g.revision})"
    return f"DRAFT - not reviewed (revision {g.revision}). Machine-generated; verify against sources."


def to_dot(g: ProcessGraph, rankdir: str = "TB", show_banner: bool = True, flow: dict | None = None) -> str:
    g = clean_graph(g)  # hidden characters from source files would make the XML invalid
    if len(g.nodes) > MAX_RENDER_NODES:
        raise RenderError(f"graph too large to render ({len(g.nodes)} nodes, max {MAX_RENDER_NODES})")
    lines = [
        "digraph process {",
        f"  graph [rankdir={rankdir}, fontname=\"Helvetica\", nodesep=0.35, ranksep=0.45, pad=0.3, labelloc=t, fontsize=16,",
        f"         label={q(g.title + (chr(10) + banner(g) if show_banner else '') + (chr(10) + _flow_line(flow) if flow and show_banner else ''))}];",
        '  node [fontname="Helvetica", fontsize=11, penwidth=1.4, margin="0.15,0.07"];',
        '  edge [fontname="Helvetica", fontsize=9, color="#475569", arrowsize=0.7];',
    ]

    def node_line(n, indent="  "):
        attrs = dict(_SHAPES.get(n.type, _SHAPES[NodeType.TASK]))
        label = n.label
        if n.type == NodeType.START:
            label = n.label if n.label.lower() != "start" else "Start"
        if n.type in (NodeType.PARALLEL_SPLIT, NodeType.PARALLEL_JOIN):
            label = "+"
        elif n.type == NodeType.MERGE:
            label = "X"
        else:
            label = _wrap(label, 20 if n.type == NodeType.DECISION else 24)
        extra = _STATUS_STYLE.get(n.evidence_status, "")
        if extra:
            attrs["style"] = attrs["style"] + "," + extra
            attrs["color"] = {EvidenceStatus.PROPOSED: "#2563EB", EvidenceStatus.CONFLICTING: "#DC2626"}.get(n.evidence_status, "#C2410C")
            if n.evidence_status == EvidenceStatus.UNKNOWN and _visual(n):
                attrs["color"] = "#475569"
        tip = f"{n.type.value} | evidence: {n.evidence_status.value}" + (f" | lane: {n.lane}" if n.lane else "")
        attrs.update(label=label, tooltip=tip, id=n.id)
        body = ", ".join(f"{k}={q(v)}" for k, v in attrs.items())
        return f"{indent}{q(n.id)} [{body}];"

    lanes: dict[str, list] = {}
    for n in g.nodes:
        if n.lane:
            lanes.setdefault(n.lane, []).append(n)
    use_lanes = 1 < len(lanes) <= 8
    for n in g.nodes:
        if not (use_lanes and n.lane):
            lines.append(node_line(n))
    if use_lanes:
        for i, (lane, members) in enumerate(lanes.items()):
            lines.append(f"  subgraph cluster_lane_{i} {{")
            lines.append(f'    label={q(lane)}; style="rounded,dashed"; color="#94A3B8"; fontcolor="#334155"; fontsize=11;')
            lines.extend(node_line(n, "    ") for n in members)
            lines.append("  }")
    for e in g.edges:
        attrs = {"id": e.id}
        if e.condition:
            attrs["label"] = _wrap(e.condition, 18)
        st = _STATUS_STYLE.get(e.evidence_status, "")
        if st:
            attrs["style"] = st
            attrs["color"] = ("#2563EB" if e.evidence_status == EvidenceStatus.PROPOSED else "#DC2626"
                              if e.evidence_status == EvidenceStatus.CONFLICTING else "#475569" if _visual(e) else "#C2410C")
        if e.kind.value == "material":
            attrs["color"] = "#7C3AED"
            attrs["style"] = "bold"
        body = ", ".join(f"{k}={q(v)}" for k, v in attrs.items())
        lines.append(f"  {q(e.source)} -> {q(e.target)} [{body}];")
    lines.append("}")
    return "\n".join(lines)


# install.bat puts a private copy of Graphviz in <app>/tools/graphviz when it is not installed system-wide.
_APP_DOT = Path(__file__).resolve().parents[1] / "tools" / "graphviz" / "bin" / "dot.exe"

_WINDOWS_DOT = [
    r"C:\Program Files\Graphviz\bin\dot.exe",
    r"C:\Program Files (x86)\Graphviz\bin\dot.exe",
]


def find_dot() -> str | None:
    """Locate the Graphviz `dot` executable (GRAPHVIZ_DOT env var, the app's own copy, PATH, default Windows dirs)."""
    env = os.environ.get("GRAPHVIZ_DOT")
    if env and Path(env).is_file():
        return env
    if _APP_DOT.is_file():
        return str(_APP_DOT)
    exe = shutil.which("dot")
    if exe:
        return exe
    for cand in _WINDOWS_DOT:
        if Path(cand).is_file():
            return cand
    return None


def graphviz_available() -> bool:
    return find_dot() is not None


def render(dot_src: str, fmt: str = "pdf", timeout: int = 30) -> bytes:
    if fmt not in {"pdf", "svg", "png", "json"}:
        raise RenderError(f"unsupported format {fmt}")
    exe = find_dot()
    if not exe:
        raise RenderError("Graphviz 'dot' executable not found. Install Graphviz (packages.txt on Streamlit Cloud).")
    args = [exe, f"-T{fmt}"]
    if fmt == "png":
        args.insert(1, "-Gdpi=160")
    try:
        proc = subprocess.run(args, input=dot_src.encode("utf-8"), capture_output=True, timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise RenderError("Graphviz timed out") from exc
    if proc.returncode != 0:
        raise RenderError("Graphviz failed: " + proc.stderr.decode("utf-8", "replace")[:300])
    return proc.stdout
