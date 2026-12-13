"""BPMN 2.0 XML export with diagram interchange (DI).

Only offered when the graph has explicit semantics: no validation errors and
no activity with ambiguous (implicit) branching. Valid XML does not imply a
sound process model.
"""

from __future__ import annotations

import xml.etree.ElementTree as ET

from ..schema import NodeType, ProcessGraph
from ..textclean import clean_graph

NS = {
    "bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL",
    "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI",
    "dc": "http://www.omg.org/spec/DD/20100524/DC",
    "di": "http://www.omg.org/spec/DD/20100524/DI",
    "xsi": "http://www.w3.org/2001/XMLSchema-instance",
}
for p, u in NS.items():
    ET.register_namespace(p, u)

TAG = {
    NodeType.START: "startEvent",
    NodeType.END: "endEvent",
    NodeType.TASK: "task",
    NodeType.SUBPROCESS: "callActivity",
    NodeType.DECISION: "exclusiveGateway",
    NodeType.MERGE: "exclusiveGateway",
    NodeType.PARALLEL_SPLIT: "parallelGateway",
    NodeType.PARALLEL_JOIN: "parallelGateway",
}


def _b(tag: str) -> str:
    return f"{{{NS['bpmn']}}}{tag}"


def _xid(raw: str, prefix: str) -> str:
    """BPMN ids must be NCNames."""
    safe = "".join(c if c.isalnum() or c in "_-." else "_" for c in raw)
    return f"{prefix}_{safe}"


# ---- layout ---------------------------------------------------------------------

SIZE = {"event": (36, 36), "gateway": (50, 50), "task": (150, 86)}
COL_W, ROW_H, LANE_PAD, POOL_LABEL = 235, 130, 14, 30
MAX_NAME = 300  # labels this long are shown whole (boxes grow); only run-on text is shortened


def short_label(text: str, limit: int = MAX_NAME) -> str:
    text = " ".join(text.split())
    return text if len(text) <= limit else text[: limit - 1].rsplit(" ", 1)[0] + "…"


def task_height(label: str) -> float:
    """Task boxes grow so the whole label fits (about 18 characters per 12px line in a 150px box)."""
    lines = -(-len(short_label(label)) // 18) + 1
    return float(max(SIZE["task"][1], lines * 15 + 16))


def _kind(t: NodeType) -> str:
    if t in (NodeType.START, NodeType.END):
        return "event"
    return "task" if t in (NodeType.TASK, NodeType.SUBPROCESS) else "gateway"


def _layers(g: ProcessGraph) -> tuple[dict[str, int], set[str]]:
    """Longest-path layering after removing back edges (found by DFS from the start events)."""
    succ: dict[str, list] = {n.id: [] for n in g.nodes}
    for e in g.edges:
        if e.source in succ and e.target in succ:
            succ[e.source].append(e)
    back, state = set(), {}
    roots = [n.id for n in g.nodes if n.type == NodeType.START] + [n.id for n in g.nodes]
    for r in roots:
        if r in state:
            continue
        stack = [(r, iter(succ[r]))]
        state[r] = 1
        while stack:
            node, it = stack[-1]
            e = next(it, None)
            if e is None:
                state[node] = 2
                stack.pop()
            elif state.get(e.target) == 1:
                back.add(e.id)
            elif e.target not in state:
                state[e.target] = 1
                stack.append((e.target, iter(succ[e.target])))
    layer = {n.id: 0 for n in g.nodes}
    for _ in range(len(g.nodes)):
        changed = False
        for e in g.edges:
            if e.id in back or e.source not in layer or e.target not in layer:
                continue
            if layer[e.target] < layer[e.source] + 1:
                layer[e.target] = layer[e.source] + 1
                changed = True
        if not changed:
            break
    return layer, back


def _lanes(g: ProcessGraph) -> dict[str, str | None]:
    lane = {n.id: n.lane for n in g.nodes}
    if not any(lane.values()):
        return lane
    for _ in range(3):  # unassigned events/gateways join a neighbour's lane
        for n in g.nodes:
            if lane[n.id]:
                continue
            nb = ([e.target for e in g.outgoing(n.id)] if n.type == NodeType.START else []) + \
                 [e.source for e in g.incoming(n.id)] + [e.target for e in g.outgoing(n.id)]
            lane[n.id] = next((lane[x] for x in nb if lane.get(x)), None)
    first = next(v for v in lane.values() if v)
    return {k: v or first for k, v in lane.items()}


def compute_layout(g: ProcessGraph) -> dict:
    """Deterministic grid layout: x by flow layer, y by lane and row. Each node owns a free grid cell,
    so shapes never overlap. Returns node boxes, lane bands, pool bounds and edge waypoints."""
    layer, back = _layers(g)
    lane_of = _lanes(g)
    row_h = max([ROW_H] + [task_height(n.label) + 44 for n in g.nodes if _kind(n.type) == "task"])
    has_lanes = any(lane_of.values())
    order = sorted({v for v in lane_of.values() if v}, key=lambda ln: min(layer[n] for n, v in lane_of.items() if v == ln)) \
        if has_lanes else [None]
    rows: dict[tuple, int] = {}
    cell: dict[str, tuple[int, int]] = {}
    for n in sorted(g.nodes, key=lambda n: (layer[n.id], g.nodes.index(n))):
        key = (lane_of[n.id] if has_lanes else None, layer[n.id])
        cell[n.id] = (layer[n.id], rows.get(key, 0))
        rows[key] = rows.get(key, 0) + 1
    x0 = 20 + POOL_LABEL + 30 if has_lanes else 40
    n_layers = max(layer.values(), default=0) + 1
    width = (x0 - 20) + n_layers * COL_W + 20
    bands, y = {}, 20
    for ln in order:
        n_rows = max([r for (lk, _), r in rows.items() if lk == ln] or [1])
        h = n_rows * row_h + 2 * LANE_PAD
        bands[ln] = (20 + POOL_LABEL, y, width - POOL_LABEL, h)
        y += h
    boxes = {}
    for n in g.nodes:
        lyr, row = cell[n.id]
        w, h = SIZE[_kind(n.type)]
        if _kind(n.type) == "task":
            h = task_height(n.label)
        bx, by, _, _ = bands[lane_of[n.id] if has_lanes else None]
        cx = x0 + lyr * COL_W + 60
        cy = by + LANE_PAD + row * row_h + row_h / 2
        boxes[n.id] = (cx - w / 2, cy - h / 2, float(w), float(h))
    channels = sorted({band[1] + LANE_PAD + r * row_h
                       for ln, band in bands.items()
                       for r in range(0, int((band[3] - 2 * LANE_PAD) // row_h) + 1)} |
                      {band[1] + band[3] - 6 for band in bands.values()})
    # Different sources in the same column get their own vertical track in the gap, so their arrows never merge.
    srcs_by_col: dict[int, list[str]] = {}
    for n in sorted(g.nodes, key=lambda n: boxes[n.id][1]):
        if g.outgoing(n.id):
            srcs_by_col.setdefault(cell[n.id][0], []).append(n.id)
    track = {sid: (i - (len(ids) - 1) / 2) * 14 for ids in srcs_by_col.values() for i, sid in enumerate(ids)}
    waypoints = {}
    for e in g.edges:
        if e.source not in boxes or e.target not in boxes:
            continue
        waypoints[e.id] = _route(e, boxes, cell, bands[lane_of[e.source] if has_lanes else None],
                                 e.id in back, x0, channels, track.get(e.source, 0.0))
    pool = (20, 20, width, y - 20) if has_lanes else None
    labels = _place_labels(g, boxes, waypoints)
    return {"boxes": boxes, "bands": bands if has_lanes else {}, "pool": pool, "waypoints": waypoints, "lane_of": lane_of,
            "labels": labels}



def _hits(path: list[tuple[float, float]], boxes: dict, skip: set[str]) -> int:
    """Number of (segment, foreign shape) crossings of an orthogonal path."""
    n = 0
    for (ax, ay), (bx, by) in zip(path, path[1:]):
        lo_x, hi_x, lo_y, hi_y = min(ax, bx), max(ax, bx), min(ay, by), max(ay, by)
        for nid, (x, y, w, h) in boxes.items():
            if nid in skip:
                continue
            if lo_x <= x + w + 3 and hi_x >= x - 3 and lo_y <= y + h + 3 and hi_y >= y - 3:
                n += 1
    return n


def _route(e, boxes, cell, src_band, is_back, x0, channels, track=0.0) -> list[tuple[float, float]]:
    """Orthogonal route that avoids other shapes: try simple elbows first, then a free horizontal channel."""
    sx, sy, sw, sh = boxes[e.source]
    tx, ty, tw, th = boxes[e.target]
    scx, scy, tcx, tcy = sx + sw / 2, sy + sh / 2, tx + tw / 2, ty + th / 2
    gap_after = x0 + cell[e.source][0] * COL_W + 60 + COL_W / 2 + track  # vertical lane between columns
    gap_before = x0 + cell[e.target][0] * COL_W + 60 - COL_W / 2
    out, inn = (sx + sw, scy), (tx, tcy)
    cands: list[list[tuple[float, float]]] = []
    if is_back or tcx < scx - 1:
        low = max(src_band[1] + src_band[3] - 6, sy + sh + 10, ty + th + 10)
        cands.append([(scx, sy + sh), (scx, low), (tcx, low), (tcx, ty + th)])
        cands.append([out, (gap_after, scy), (gap_after, low), (gap_before, low), (gap_before, tcy), inn])
        for cy in sorted(channels, key=lambda c: abs(c - low)):
            cands.append([out, (gap_after, scy), (gap_after, cy), (gap_before, cy), (gap_before, tcy), inn])
    elif abs(tcx - scx) < 1:
        cands.append([(scx, sy + sh), (tcx, ty)] if tcy > scy else [(scx, sy), (tcx, ty + th)])
        cands.append([out, (gap_after, scy), (gap_after, tcy), (tx + tw, tcy)])
    else:
        if abs(tcy - scy) < 1:
            cands.append([out, inn])
        cands.append([out, (gap_after, scy), (gap_after, tcy), inn])
        cands.append([out, (gap_before, scy), (gap_before, tcy), inn])
        for cy in sorted(channels, key=lambda c: abs(c - scy)):
            cands.append([out, (gap_after, scy), (gap_after, cy), (gap_before, cy), (gap_before, tcy), inn])
    skip = {e.source, e.target}
    best = min(cands, key=lambda p: (_hits(p, boxes, skip), cands.index(p)))
    # drop zero-length / collinear points
    clean = [best[0]]
    for pt in best[1:]:
        if abs(pt[0] - clean[-1][0]) > 0.5 or abs(pt[1] - clean[-1][1]) > 0.5:
            clean.append(pt)
    return clean


def _rect_hits(r, boxes: dict, segs: list, placed: list, skip=()) -> int:
    x, y, w, h = r
    n = 0
    for nid, (bx, by, bw, bh) in boxes.items():
        if nid not in skip and x < bx + bw and x + w > bx and y < by + bh and y + h > by:
            n += 3
    for (ax, ay), (bx, by) in segs:
        if x < max(ax, bx) + 1 and x + w > min(ax, bx) - 1 and y < max(ay, by) + 1 and y + h > min(ay, by) - 1:
            n += 1
    for px, py, pw, ph in placed:
        if x < px + pw and x + w > px and y < py + ph and y + h > py:
            n += 2
    return n


def label_size(text: str, max_w: float = 120.0) -> tuple[float, float]:
    """Approximate size of an external label (11px Arial-like font, wrapped)."""
    chars = max(1, int(max_w // 6.5))
    lines = max(1, -(-len(text) // chars) + (1 if len(text) > chars else 0))
    return min(max_w, 6.0 * len(text) + 8), 14.0 * min(lines, 8)


def _place_labels(g: ProcessGraph, boxes: dict, waypoints: dict) -> dict[str, tuple[float, float, float, float]]:
    """External labels for events, gateways and conditional arrows, placed where they cover no shape, line or label."""
    segs = [s for wps in waypoints.values() for s in zip(wps, wps[1:])]
    placed: list = []
    out: dict[str, tuple[float, float, float, float]] = {}
    for n in g.nodes:
        if _kind(n.type) == "task" or n.id not in boxes:
            continue
        x, y, w, h = boxes[n.id]
        lw, lh = label_size(short_label(n.label), 170)
        cx = x + w / 2
        cands = [(cx - lw / 2, y + h + 4, lw, lh), (cx - lw / 2, y - lh - 4, lw, lh),
                 (x + w + 4, y + h - 2, lw, lh), (x + w + 4, y - lh + 2, lw, lh),
                 (x - lw - 4, y + h - 2, lw, lh), (x - lw - 4, y - lh + 2, lw, lh)]
        best = min(cands, key=lambda r: (_rect_hits(r, boxes, segs, placed), cands.index(r)))
        out[n.id] = best
        placed.append(best)
    for e in g.edges:
        wps = waypoints.get(e.id) or []
        if not e.condition or len(wps) < 2:
            continue
        lw, lh = label_size(e.condition, 110)
        legs = list(zip(wps, wps[1:]))
        horiz = [(a, b) for a, b in legs if abs(a[1] - b[1]) < 1 and abs(a[0] - b[0]) >= lw + 10]
        vert = [(a, b) for a, b in legs if abs(a[0] - b[0]) < 1 and abs(a[1] - b[1]) >= lh + 6]
        cands = []
        # Prefer the leg nearest the target: legs leaving a gateway are often shared by several arrows.
        for (ax, ay), (bx, _by) in reversed(horiz):
            x0 = min(ax, bx) + 6 if bx > ax else max(ax, bx) - lw - 6
            cands += [(x0, ay - lh - 3, lw, lh), (x0, ay + 3, lw, lh)]
        for (ax, ay), (_bx, by) in vert:
            my = (ay + by) / 2 - lh / 2
            cands += [(ax + 5, my, lw, lh), (ax - lw - 5, my, lw, lh)]
        if not cands:
            cands = [(wps[0][0] + 5, wps[0][1] - lh - 3, lw, lh)]
        best = min(cands, key=lambda r: (_rect_hits(r, boxes, segs, placed), cands.index(r)))
        out[e.id] = best
        placed.append(best)
    return out


def to_bpmn_xml(g: ProcessGraph) -> bytes:
    g = clean_graph(g)  # hidden characters from source files would make the XML invalid
    lay = compute_layout(g)
    defs = ET.Element(_b("definitions"), {
        "id": "Definitions_1",
        "targetNamespace": "https://github.com/processai-studio",
        "exporter": "ProcessAI Studio",
        "exporterVersion": g.schema_version,
    })
    if lay["pool"]:
        collab = ET.SubElement(defs, _b("collaboration"), {"id": "Collaboration_1"})
        ET.SubElement(collab, _b("participant"), {"id": "Participant_1", "name": g.title, "processRef": "Process_1"})
    proc = ET.SubElement(defs, _b("process"), {"id": "Process_1", "name": g.title, "isExecutable": "false"})
    doc = ET.SubElement(proc, _b("documentation"))
    doc.text = f"Review status: {g.review_status.value}; revision {g.revision}. Generated from source evidence; verify before use."

    nid = {n.id: _xid(n.id, "Node") for n in g.nodes}
    eid = {e.id: _xid(e.id, "Flow") for e in g.edges}
    lane_ids = {}
    if lay["bands"]:
        ls = ET.SubElement(proc, _b("laneSet"), {"id": "LaneSet_1"})
        for i, ln in enumerate(lay["bands"], start=1):
            lane_ids[ln] = f"Lane_{i}"
            le = ET.SubElement(ls, _b("lane"), {"id": lane_ids[ln], "name": ln})
            for n in g.nodes:
                if lay["lane_of"][n.id] == ln:
                    ET.SubElement(le, _b("flowNodeRef")).text = nid[n.id]

    for n in g.nodes:
        attrs = {"id": nid[n.id], "name": short_label(n.label)}
        if n.type in (NodeType.DECISION, NodeType.MERGE, NodeType.PARALLEL_SPLIT, NodeType.PARALLEL_JOIN):
            outs = g.outgoing(n.id)
            attrs["gatewayDirection"] = "Diverging" if len(outs) > 1 else "Converging"
        el = ET.SubElement(proc, _b(TAG[n.type]), attrs)
        full = "\n".join(t for t in ((n.label if short_label(n.label) != n.label else ""), n.description) if t)
        if full:
            ET.SubElement(el, _b("documentation")).text = full
        for e in g.incoming(n.id):
            ET.SubElement(el, _b("incoming")).text = eid[e.id]
        for e in g.outgoing(n.id):
            ET.SubElement(el, _b("outgoing")).text = eid[e.id]
    for e in g.edges:
        attrs = {"id": eid[e.id], "sourceRef": nid[e.source], "targetRef": nid[e.target]}
        if e.condition:
            attrs["name"] = e.condition
        fl = ET.SubElement(proc, _b("sequenceFlow"), attrs)
        src = g.node_map()[e.source]
        if e.condition and src.type == NodeType.DECISION:
            ce = ET.SubElement(fl, _b("conditionExpression"), {f"{{{NS['xsi']}}}type": "bpmn:tFormalExpression"})
            ce.text = e.condition

    # ---- diagram interchange -------------------------------------------------
    di = lambda tag: f"{{{NS['bpmndi']}}}{tag}"  # noqa: E731
    dc = lambda tag: f"{{{NS['dc']}}}{tag}"  # noqa: E731
    diagram = ET.SubElement(defs, di("BPMNDiagram"), {"id": "Diagram_1"})
    plane = ET.SubElement(diagram, di("BPMNPlane"), {"id": "Plane_1",
                                                      "bpmnElement": "Collaboration_1" if lay["pool"] else "Process_1"})

    def bounds(parent, x, y, w, h):
        ET.SubElement(parent, dc("Bounds"), {"x": f"{x:.0f}", "y": f"{y:.0f}", "width": f"{w:.0f}", "height": f"{h:.0f}"})

    if lay["pool"]:
        sh = ET.SubElement(plane, di("BPMNShape"), {"id": "Participant_1_di", "bpmnElement": "Participant_1", "isHorizontal": "true"})
        bounds(sh, *lay["pool"])
        for ln, band in lay["bands"].items():
            sh = ET.SubElement(plane, di("BPMNShape"), {"id": f"{lane_ids[ln]}_di", "bpmnElement": lane_ids[ln], "isHorizontal": "true"})
            bounds(sh, *band)
    for n in g.nodes:
        x, y, w, h = lay["boxes"][n.id]
        sh = ET.SubElement(plane, di("BPMNShape"), {"id": f"{nid[n.id]}_di", "bpmnElement": nid[n.id]})
        if _kind(n.type) == "gateway":
            sh.set("isMarkerVisible", "true")
        bounds(sh, x, y, w, h)
        if n.id in lay["labels"]:  # event/gateway names sit outside the shape, clear of arrows
            bounds(ET.SubElement(sh, di("BPMNLabel")), *lay["labels"][n.id])
    for e in g.edges:
        ed = ET.SubElement(plane, di("BPMNEdge"), {"id": f"{eid[e.id]}_di", "bpmnElement": eid[e.id]})
        wps = lay["waypoints"].get(e.id, [])
        for x, y in wps:
            ET.SubElement(ed, f"{{{NS['di']}}}waypoint", {"x": f"{x:.0f}", "y": f"{y:.0f}"})
        if e.id in lay["labels"]:
            bounds(ET.SubElement(ed, di("BPMNLabel")), *lay["labels"][e.id])
    ET.indent(defs)
    return b'<?xml version="1.0" encoding="UTF-8"?>\n' + ET.tostring(defs, encoding="utf-8")
