"""Offline rule-based extractor (no API key, no network).

It is deliberately conservative: it only reads EXPLICIT structure
- numbered/bulleted procedure steps in text,
- "If ..., ... Otherwise ..." branches and "go to / return to step N" jumps,
- route tables with Step / Activity / Next / Condition / Role columns.
It never interprets free prose or images; those become open questions so the
user knows to switch to an AI engine. It also serves as the simple baseline
for benchmarks.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field

from .compact import Extraction, XEdge, XEvidence, XNode
from .provider import Provider
from .schema import SourceBlock

STEP_RE = re.compile(r"^\s*(?:step\s*)?(\d{1,3})\s*[.):\-]\s+(.+)$", re.IGNORECASE)
BULLET_RE = re.compile(r"^\s*[-*•▪]\s+(.+)$")
IF_RE = re.compile(r"^(?:if|when|in case|where)\s+(?P<cond>.+?)\s*,\s+(?:then\s+)?(?P<act>.+)$", re.IGNORECASE)
ELSE_RE = re.compile(r"^(?:otherwise|else|if not|if no)\s*,?\s*(?P<act>.+)$", re.IGNORECASE)
GOTO_RE = re.compile(r"\b(?:go|return|proceed|continue|loop|jump|skip)(?:\s+back)?\s+(?:to|with)\s+step\s+(\d{1,3})\b", re.IGNORECASE)
END_RE = re.compile(r"\b(?:end|terminate|stop|close)\s+(?:the\s+)?(?:process|procedure|workflow)\b|\bprocess ends\b", re.IGNORECASE)
ROLE_RE = re.compile(r"^(?:\[(?P<r1>[^\]]{2,40})\]|(?P<r2>[A-Z][A-Za-z/&]+(?:\s[A-Za-z/&]+){0,3}))\s*:\s+(?P<rest>.+)$")
SENT_SPLIT = re.compile(r"(?<=[.;!?])\s+(?=[A-Z])")
HEADING_RE = re.compile(r"^(?:[A-Z0-9 /&\-]{4,60}|.{2,60}:)$")


@dataclass
class Step:
    num: int
    text: str
    block_id: str
    role: str = ""
    first_node: str = ""
    last_nodes: list[str] = field(default_factory=list)  # nodes that flow to the next step
    pending_cond: dict[str, str] = field(default_factory=dict)  # node -> condition for flow to next step


LABEL_LIMIT = 260  # a box shows the whole step sentence; only run-on text beyond this is shortened


def _short(label: str, limit: int = LABEL_LIMIT) -> str:
    label = " ".join(label.split()).strip().rstrip(".;:")
    if label[:1].islower():
        label = label[0].upper() + label[1:]
    if len(label) <= limit:
        return label
    cut = label[:limit].rsplit(" ", 1)[0].rstrip(",;:")
    return cut + "…"


CHECK_RE = re.compile(r"^(?:[A-Z][\w/&-]*(?:\s+[\w/&-]+){0,5}\s+)?(?:checks?|verif(?:y|ies)|determines?|decides?|confirms?|"
                      r"assess(?:es)?|establish(?:es)?|finds? out)\s+(?:whether|if)\s+(.+)$", re.IGNORECASE)
PRONOUN_YES = re.compile(r"^(?:so|yes|it|they|this|that)(?:\s+(?:does|do|is|are|has|have|applies|apply|holds|exists))?$", re.IGNORECASE)
PRONOUN_NO = re.compile(r"^(?:not|no|it|they|this|that)(?:\s+(?:does|do|is|are|has|have))?(?:\s*not|n't)$", re.IGNORECASE)


def _branch_label(cond: str, clause: str) -> str:
    """Label for the first branch: yes/no relative to the checked clause, else the condition itself."""
    c = cond.strip().lower()
    if c in {"yes", "no"}:
        return c
    if PRONOUN_YES.match(c):  # "If it does, ..." after "check whether X"
        return "yes"
    if PRONOUN_NO.match(c):
        return "no"
    if not clause:
        return "yes"
    norm = lambda t: " ".join(re.sub(r"\b(the|a|an)\b", " ", t.lower()).split())  # noqa: E731
    if norm(c) == norm(clause):
        return "yes"
    if norm(re.sub(r"\b(not|no longer)\s+", "", c)) == norm(clause) or norm(c.replace("n't", "")) == norm(clause):
        return "no"
    return _short(cond, 40)


def _trim(text: str) -> str:
    return re.sub(r"(?:\s+(?:and|then))+\s*$", "", text.strip(" ,.;"), flags=re.IGNORECASE).strip(" ,.;")


def _looks_like_heading(text: str) -> bool:
    """'2. Impact analysis': a few words, no sentence punctuation."""
    return len(text.split()) <= 8 and not text.rstrip().endswith((".", ":", "?", "!", ";", ","))


def _parse_steps(block: SourceBlock) -> list[tuple[int | None, str, bool]]:
    """Return (number or None for bullets, text, looks_like_heading) items, joining wrapped continuation lines."""
    items: list[list] = []
    lines = [raw.strip() for raw in block.text.split("\n")]
    # PDF lines are wrapped at the page width: a line about as long as the longest one continues on the next line
    wrapped_pdf = block.locator.startswith(("page", "scanned page"))
    long_lines = sorted(len(x) for x in lines if len(x) >= 40)
    full = long_lines[len(long_lines) // 2] if long_lines else 0  # typical width of a full line
    prev_full = False
    for line in lines:
        if not line:
            prev_full = False
            continue
        m = STEP_RE.match(line)
        b = BULLET_RE.match(line) if not m else None
        if m:
            text = m.group(2).strip()
            items.append([int(m.group(1)), text, _looks_like_heading(text) and not (wrapped_pdf and len(line) >= 0.8 * full)])
        elif b:
            items.append([None, b.group(1).strip(), False])
        elif items and items[-1][0] != -1 and not (items[-1][2] and line[:1].isupper()) and (
                prev_full or not items[-1][1].endswith((".", ":", "?", "!")) or line[:1].islower()):
            # continuation of a wrapped step line (a heading is not continued by a new sentence)
            items[-1][1] += " " + line
        else:
            items.append([-1, line, False])  # heading / prose marker (ignored but breaks continuation)
        prev_full = wrapped_pdf and full >= 50 and len(line) >= 0.8 * full
    return [(n, t, h) for n, t, h in items if n != -1]


class _Builder:
    def __init__(self):
        self.nodes: list[XNode] = []
        self.edges: list[XEdge] = []
        self.questions: list[str] = []
        self._n = 0

    def node(self, label: str, typ: str, ev: list[XEvidence] | None = None, lane: str = "") -> str:
        self._n += 1
        nid = f"n{self._n}"
        self.nodes.append(XNode(id=nid, label=_short(label), type=typ, lane=lane, evidence=ev or []))
        return nid

    def edge(self, s: str, t: str, cond: str = "", ev: list[XEvidence] | None = None, inferred: bool = False) -> None:
        if not any(e.source == s and e.target == t and e.condition == cond for e in self.edges):
            self.edges.append(XEdge(source=s, target=t, condition=cond, evidence=ev or [], inferred=inferred))


def _split_role(text: str) -> tuple[str, str]:
    m = ROLE_RE.match(text)
    if m:
        role = (m.group("r1") or m.group("r2") or "").strip()
        if len(role.split()) <= 4:
            return role, m.group("rest").strip()
    return "", text


def _from_steps(steps: list[Step], b: _Builder) -> None:
    by_num: dict[int, Step] = {}
    start = b.node("Start", "start")
    end_id: str | None = None

    def end_node() -> str:
        nonlocal end_id
        if end_id is None:
            end_id = b.node("End", "end")
        return end_id

    # pass 1: create nodes for each step
    for st in steps:
        role, text = _split_role(st.text)
        st.role = role
        sentences = [s.strip() for s in SENT_SPLIT.split(text) if s.strip()]
        lead, branches = [], []
        for s in sentences:
            mi, me = IF_RE.match(s), ELSE_RE.match(s)
            if me and branches:
                branches.append(("otherwise" if me.group(0).lower().startswith(("otherwise", "else")) else "no", me.group("act"), s))
            elif mi:
                # inline "If A, do X; otherwise do Y"
                act = mi.group("act")
                alt = None
                parts = re.split(r"[;,]\s*(?:otherwise|else)\s*,?\s*", act, maxsplit=1, flags=re.IGNORECASE)
                if len(parts) == 2:
                    act, alt = parts
                branches.append((mi.group("cond"), act, s))
                if alt:
                    branches.append(("otherwise", alt, s))
            elif not branches:
                lead.append(s)
            else:
                # sentence after a branch belongs to the last branch's action
                c, a, q = branches[-1]
                branches[-1] = (c, a + " " + s, q + " " + s)
        prev = None
        check = CHECK_RE.match(lead[0]) if (lead and branches and len(lead) == 1) else None
        if lead and not check:
            label = lead[0]
            prev = b.node(label, "task", [XEvidence(block_id=st.block_id, quote=lead[0])], lane=role)
            st.first_node = prev
        if branches:
            cond0 = branches[0][0]
            if check:  # "Check whether X. If X, ... Otherwise ..." is one decision, not a task plus a decision
                clause = check.group(1).strip().rstrip(".")
                q, quote0 = re.sub(r"^(?:the|a|an)\s+", "", clause, flags=re.IGNORECASE), lead[0]
            else:
                q = cond0 if cond0.lower() not in {"yes", "no", "so", "approved", "not approved"} else (lead[0] if lead else cond0)
                quote0, clause = branches[0][2], ""
            dec = b.node(_short(q, 140).rstrip("?") + "?", "decision", [XEvidence(block_id=st.block_id, quote=quote0)], lane=role)
            if prev:
                b.edge(prev, dec, ev=[XEvidence(block_id=st.block_id, quote=branches[0][2])])
            else:
                st.first_node = dec
            first_label = _branch_label(cond0, clause)
            st._branches = []  # type: ignore[attr-defined]
            for k, (cond, act, quote) in enumerate(branches):
                ev = [XEvidence(block_id=st.block_id, quote=quote)]
                if k == 0:
                    cond = first_label
                elif cond.lower() in {"otherwise", "else", "no"} and first_label in {"yes", "no"}:
                    cond = "no" if first_label == "yes" else "yes"
                elif cond.lower() in {"otherwise", "else"}:
                    cond = "otherwise"
                st._branches.append((dec, cond, act.strip(), ev))  # type: ignore[attr-defined]
            if len(branches) == 1:
                # single "If X, ..." with no else: the alternative is to continue with the next step
                st.last_nodes.append(dec)
                st.pending_cond[dec] = {"yes": "no", "no": "yes"}.get(first_label, "otherwise")
        elif prev:
            st.last_nodes.append(prev)
        by_num[st.num] = st

    # pass 2: wire branches, jumps and sequence
    b.edge(start, steps[0].first_node)
    for i, st in enumerate(steps):
        nxt = steps[i + 1] if i + 1 < len(steps) else None
        for dec, cond, act, ev in getattr(st, "_branches", []):
            goto = GOTO_RE.search(act)
            short_cond = cond.lower() if cond.lower() in {"yes", "no", "otherwise"} else _short(cond, 40)
            if goto and int(goto.group(1)) in by_num and by_num[int(goto.group(1))].first_node:
                b.edge(dec, by_num[int(goto.group(1))].first_node, short_cond, ev)
                pre = _trim(act[: goto.start()])
                if len(pre) > 8:  # e.g. "notify the customer and return to step 2"
                    task = b.node(pre, "task", ev, lane=st.role)
                    b.edges.pop()
                    b.edge(dec, task, short_cond, ev)
                    b.edge(task, by_num[int(goto.group(1))].first_node, ev=ev)
            elif END_RE.search(act):
                pre = _trim(END_RE.split(act)[0])
                if len(pre) > 8:
                    task = b.node(pre, "task", ev, lane=st.role)
                    b.edge(dec, task, short_cond, ev)
                    b.edge(task, end_node())
                else:
                    b.edge(dec, end_node(), short_cond, ev)
            else:
                task = b.node(act, "task", ev, lane=st.role)
                b.edge(dec, task, short_cond, ev)
                st.last_nodes.append(task)
        target = nxt.first_node if nxt else end_node()
        for ln in st.last_nodes:
            b.edge(ln, target, st.pending_cond.get(ln, ""))


def _route_table(block: SourceBlock, b: _Builder) -> bool:
    rows = [r.split(" | ") for r in block.text.split("\n")]
    if len(rows) < 2:
        return False
    header = [h.strip().lower() for h in rows[0]]

    def col(*names):
        for i, h in enumerate(header):
            if any(h == n or h.startswith(n) for n in names):
                return i
        return None

    c_id, c_act = col("step", "id", "#", "no"), col("activity", "task", "action", "description", "name")
    c_next, c_cond, c_role = col("next"), col("condition", "decision"), col("role", "owner", "actor", "responsible", "lane")
    if c_act is None or c_next is None or c_id is None:
        return False
    ids: dict[str, str] = {}
    recs = []
    for r in rows[1:]:
        if len(r) <= max(c_id, c_act, c_next):
            continue
        sid, act = r[c_id].strip(), r[c_act].strip()
        if not sid or not act:
            continue
        line = " | ".join(r)
        ev = [XEvidence(block_id=block.id, quote=line)]
        is_dec = act.endswith("?") or (c_cond is not None and len(r) > c_cond and r[c_cond].strip().lower() in {"decision", "xor"})
        lane = r[c_role].strip() if c_role is not None and len(r) > c_role else ""
        ids[sid] = b.node(act, "decision" if is_dec else "task", ev, lane=lane)
        recs.append((sid, r[c_next], ev))
    if not ids:
        return False
    end_id = None
    has_in = set()
    for sid, nxt, ev in recs:
        for part in re.split(r"[;,]", nxt):
            part = part.strip()
            if not part:
                continue
            m = re.match(r"^(?P<t>[^()]+?)\s*(?:\((?P<c>[^)]*)\))?$", part)
            tgt, cond = (m.group("t").strip(), (m.group("c") or "").strip()) if m else (part, "")
            if tgt.lower() in {"end", "stop", "done", "-"}:
                end_id = end_id or b.node("End", "end")
                b.edge(ids[sid], end_id, cond, ev)
            elif tgt in ids:
                b.edge(ids[sid], ids[tgt], cond, ev)
                has_in.add(tgt)
            else:
                b.questions.append(f"Route table row {sid} refers to unknown next step '{tgt}'.")
    start = b.node("Start", "start")
    for sid, _, _ in recs:
        if sid not in has_in:
            b.edge(start, ids[sid])
            break
    return True


VERB_START = re.compile(
    r"^(?:please\s+)?(?:add|analy[sz]e|apply|approve|archive|arrange|assess|assign|book|calculate|call|check|close|collect|"
    r"complete|confirm|contact|create|decide|define|deliver|deploy|design|determine|document|draft|enter|escalate|"
    r"evaluate|examine|fill|file|forward|hand|identify|implement|inform|inspect|install|investigate|issue|label|load|"
    r"log|maintain|measure|monitor|move|notify|obtain|open|order|pack|pay|perform|pick|place|plan|post|prepare|print|"
    r"process|publish|record|register|reject|release|remove|repair|replace|report|request|resolve|return|review|"
    r"route|run|save|scan|schedule|select|send|set|ship|sign|store|submit|test|track|transfer|unload|update|upload|"
    r"validate|verify|write)\b", re.IGNORECASE)
MODAL_RE = re.compile(r"\b(?:shall|must|will|should|needs? to|is required to|then)\s+(?:be\s+)?\w+", re.IGNORECASE)


@dataclass
class _Candidate:
    source_id: str
    rank: int  # 4 route table, 3 explicit steps or diagram, 1 proposed sequence
    builder: _Builder
    title: str


def _heading(blocks: list[SourceBlock]) -> str:
    first = next((x for x in blocks if x.kind != "image"), None)
    return next((ln.strip() for ln in (first.text.split("\n") if first else [])
                 if 3 < len(ln.strip()) <= 70 and not STEP_RE.match(ln) and not BULLET_RE.match(ln)
                 and not ln.strip().endswith(".")), "")


def _proposed_sequence(items: list[tuple[str, str, bool]], b: _Builder, what: str) -> None:
    """Chain (label, block_id, quote_is_exact) items in reading order; every edge is marked as assumed."""
    prev = b.node("Start", "start")
    for label, bid, _exact in items:
        n = b.node(label, "task", [XEvidence(block_id=bid, quote=label)])
        b.edge(prev, n, inferred=True)
        prev = n
    b.edge(prev, b.node("End", "end"), inferred=True)
    b.questions.append(f"No explicit flow was found, so {what} are chained in reading order as a PROPOSED sequence "
                       "(dotted arrows). Confirm or correct the order.")


def _prose_items(blocks: list[SourceBlock], limit: int = 25) -> list[tuple[str, str, bool]]:
    sents: list[tuple[str, str, bool]] = []
    fallback: list[tuple[str, str, bool]] = []
    for blk in blocks:
        if blk.kind != "text":
            continue
        for para in re.split(r"\n\s*\n|\n(?=[A-Z])", blk.text):
            for sent in SENT_SPLIT.split(" ".join(para.split())):
                sent = sent.strip()
                words = len(sent.split())
                if not 3 <= words <= 35:
                    continue
                if VERB_START.match(sent) or MODAL_RE.search(sent):
                    sents.append((sent.rstrip("."), blk.id, True))
                elif len(fallback) < limit and words >= 4:
                    fallback.append((sent.rstrip("."), blk.id, True))
    return (sents or fallback)[:limit]


def _table_items(blocks: list[SourceBlock], limit: int = 30) -> list[tuple[str, str, bool]]:
    items = []
    for blk in blocks:
        if blk.kind != "table":
            continue
        for row in blk.text.split("\n")[1:]:
            cells = [c.strip() for c in row.split(" | ") if c.strip()]
            text_cells = [c for c in cells if re.search(r"[A-Za-z]{3}", c)]
            if text_cells:
                items.append((max(text_cells, key=len), blk.id, True))
    return items[:limit]


def _from_diagram(res, img_block: SourceBlock, text_blocks: list[SourceBlock], b: _Builder) -> int:
    """Turn a DiagramResult into nodes/edges. Returns the number of edges read from geometry."""
    from .evidence import quote_in_block

    def cite(quote: str) -> list[XEvidence]:
        for tb in text_blocks:  # prefer the PDF text layer: then the quote can be verified
            if quote_in_block(quote, tb):
                return [XEvidence(block_id=tb.id, quote=quote)]
        return [XEvidence(block_id=img_block.id, quote=quote)]

    connected = {e.source for e in res.edges} | {e.target for e in res.edges}
    keep = [n for n in res.nodes if n.id in connected] if res.edges else res.nodes
    dropped = [n for n in res.nodes if n not in keep]
    if dropped:
        b.questions.append("Text boxes without connections were treated as annotations: "
                           + ", ".join(f"'{n.label[:40]}'" for n in dropped[:5]) + ".")
    if not res.edges:
        if len(keep) >= 2:
            ordered = sorted(keep, key=lambda n: (n.bbox[1] // 40, n.bbox[0]))
            _proposed_sequence([(n.label, cite(n.texts[0].text)[0].block_id, True) for n in ordered], b, "the shapes in the drawing")
        return 0
    ids = {}
    for n in keep:
        ids[n.id] = b.node(n.label, n.type, cite(n.texts[0].text))
    # an activity with several labelled exits is a gateway the drawing does not draw explicitly
    for n in keep:
        outs = [e for e in res.edges if e.source == n.id]
        if n.type == "task" and len(outs) >= 2 and all(e.condition for e in outs):
            title = n.label.split(":")[0]
            dec = b.node(f"Result of {title}?", "decision", cite(outs[0].condition))
            b.edge(ids[n.id], dec)
            ids[n.id + "#dec"] = dec
    from_ocr = not img_block.layout
    for e in res.edges:
        src = ids.get(e.source + "#dec", ids[e.source])
        ev = cite(e.condition) if e.condition else []
        if not ev and from_ocr:  # the arrow itself is the (visual) evidence
            ev = [XEvidence(block_id=img_block.id, quote="arrow in drawing")]
        b.edge(src, ids[e.target], e.condition, ev)
    note = "the PDF drawing" if any(ev.block_id != img_block.id for x in b.nodes for ev in x.evidence) else "the image (OCR)"
    b.questions.append(f"Arrows were read from the geometry of {note}; arrow direction comes from arrowhead detection. "
                       "Check the diagram against the original before approving.")
    return len(res.edges)


def _cross_check(main: _Builder, other: _Candidate) -> None:
    """Compare another document's flow with the main model: add supporting quotes, flag contradictions and gaps."""
    from collections import deque

    from .evaluation import similarity

    steps = lambda bld: [n for n in bld.nodes if n.type in ("task", "decision")]  # noqa: E731
    mapping: dict[str, str] = {}
    pairs = sorted(((similarity(o.label, m.label), o.id, m.id) for o in steps(other.builder) for m in steps(main)), reverse=True)
    used = set()
    for sc, oid, mid in pairs:
        if sc >= 0.6 and oid not in mapping and mid not in used:
            mapping[oid] = mid
            used.add(mid)
    nm = {n.id: n for n in main.nodes}
    onm = {n.id: n for n in other.builder.nodes}
    for oid, mid in mapping.items():  # independent confirmation from a second source
        nm[mid].evidence += [e for e in onm[oid].evidence if e not in nm[mid].evidence]
    # BFS depth from start in the main model gives the documented order
    start = next((n.id for n in main.nodes if n.type == "start"), None)
    depth: dict[str, int] = {}
    if start:
        depth[start] = 0
        q = deque([start])
        while q:
            cur = q.popleft()
            for e in main.edges:
                if e.source == cur and e.target not in depth:
                    depth[e.target] = depth[cur] + 1
                    q.append(e.target)
    flagged = 0
    for e in other.builder.edges:
        a, b = mapping.get(e.source), mapping.get(e.target)
        if not a or not b or a not in depth or b not in depth:
            continue
        if depth[a] > depth[b]:
            note = (f"{other.source_id} puts '{onm[e.source].label}' before '{onm[e.target].label}', "
                    f"but the main document has the opposite order.")
            for nid in (a, b):
                nm[nid].conflict = nm[nid].conflict or note
                nm[nid].evidence += [v for v in e.evidence if v not in nm[nid].evidence]
            flagged += 1
    missing = [onm[o].label for o in onm if onm[o].type in ("task", "decision") and o not in mapping]
    if missing:
        main.questions.append(f"{other.source_id} mentions step(s) not in the model: " + "; ".join(f"'{m}'" for m in missing[:5]) + ".")
    if not flagged and not missing:
        main.questions.append(f"{other.source_id} was compared with the model and agrees with it.")


class HeuristicProvider(Provider):
    name = "offline-rules"
    model_id = "rules-v2"

    def extract(self, *, task, mode, blocks_text, images, existing, chunk_no, n_chunks, raw_blocks=None):
        blocks: list[SourceBlock] = raw_blocks or []
        image_data = {bid: data for bid, data, _ in images or []}
        by_source: dict[str, list[SourceBlock]] = {}
        for blk in blocks:
            by_source.setdefault(blk.source_id, []).append(blk)
        cands = [c for sid, blks in by_source.items() if (c := self._best_for_source(sid, blks, image_data))]
        if not cands:
            b = _Builder()
            b.questions.append("No readable process content was found in the uploaded files.")
            return Extraction(title="No process found", nodes=[], edges=[], open_questions=b.questions)
        best = max(cands, key=lambda c: (c.rank, len(c.builder.nodes)))
        others = [c for c in cands if c is not best]
        b = best.builder
        for c in others:
            if c.rank >= 3:
                _cross_check(b, c)
            else:
                b.questions.append(f"Source {c.source_id} has no explicit flow, so it was not compared.")
        return Extraction(title=best.title, nodes=b.nodes, edges=b.edges, open_questions=b.questions)

    def _best_for_source(self, sid: str, blks: list[SourceBlock], image_data: dict[str, bytes]) -> _Candidate | None:
        # 1) route table
        for blk in blks:
            b = _Builder()
            if blk.kind == "table" and _route_table(blk, b):
                return _Candidate(sid, 4, b, "Process from route table")
        # 2) numbered or bulleted steps
        parsed = [(num, text, heading, blk.id) for blk in blks if blk.kind != "image" for num, text, heading in _parse_steps(blk)]
        numbers = [num for num, *_ in parsed if num is not None]
        if len(numbers) != len(set(numbers)):  # two numbering schemes: "2. Impact analysis" headings and "7. The ..." steps
            parsed = [x for x in parsed if not x[2]]
        steps: list[Step] = []
        for num, text, _is_heading, bid in parsed:
            steps.append(Step(num=num if num is not None else len(steps) + 1, text=text, block_id=bid))
        if len(steps) >= 2:
            b = _Builder()
            _from_steps(steps, b)
            return _Candidate(sid, 3, b, _heading(blks) or "Documented procedure")
        # 3) diagrams: PDF drawings (text layer) or images (OCR)
        from . import diagram

        text_blocks = [x for x in blks if x.kind != "image"]
        for blk in blks:
            if blk.kind != "image" or blk.id not in image_data:
                continue
            b = _Builder()
            if not diagram.available():
                b.questions.append("Diagram reading needs OpenCV (installed with rapidocr-onnxruntime).")
                continue
            texts = [diagram.TextBox(**t) for t in blk.layout] if blk.layout else None
            res = diagram.analyze_image_bytes(image_data[blk.id], texts)
            b.questions += res.notes
            n_edges = _from_diagram(res, blk, text_blocks, b)
            if b.nodes:
                title = next((t.text for t in sorted(res.free_text, key=lambda t: t.y0) if len(t.text) <= 70), "") or "Process from diagram"
                return _Candidate(sid, 3 if n_edges else 1, b, diagram._clean_label(title))
        # 4) any text: a clearly labelled proposed sequence
        items = _prose_items(blks) or _table_items(blks)
        if len(items) >= 2:
            b = _Builder()
            _proposed_sequence(items, b, "sentences that describe actions" if _prose_items(blks) else "table rows")
            return _Candidate(sid, 1, b, _heading(blks) or "Proposed process")
        return None
