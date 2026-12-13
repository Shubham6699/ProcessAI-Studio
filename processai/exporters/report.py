"""Markdown evidence and review report."""

from __future__ import annotations

from ..render import banner
from ..schema import ProcessGraph, Source


def _cell(s: str) -> str:
    return (s or "").replace("|", "\\|").replace("\n", " ")


def evidence_report(g: ProcessGraph, sources: list[Source], findings: list[dict], coverage: dict | None = None,
                    flow: dict | None = None) -> str:
    nm = g.node_map()
    out = [f"# Evidence report: {g.title}", "", f"**Status:** {banner(g)}", ""]
    if flow:
        out += [f"## Flow check: **{flow['verdict']}**", "", flow["summary"], "", "| Check | Result | Detail |", "|---|---|---|"]
        res = {"pass": "PASS", "fail": "FAIL", "visual": "CHECK VISUALLY", "confirmed": "CONFIRMED VISUALLY"}
        out += [f"| {c['name']} | {res.get(c.get('status'), 'PASS' if c['passed'] else 'FAIL')} | {_cell(c['detail'])} |"
                for c in flow["checks"]]
        out += [""] + [f"- {n}" for n in flow.get("notes", [])]
        out += ["", "_YES means consistent with the sources by every automatic check; it is not proof that the real process is correct. "
                "NEEDS VISUAL CHECK means only image-read parts remain unverified; a person must compare them with the source image._", ""]
    prov = g.provenance or {}
    if prov:
        out += ["**Provenance:** " + ", ".join(f"{k}={v}" for k, v in prov.items() if k != "usage"), ""]
    out += ["## Sources", "", "| ID | File | Type | SHA-256 | Warnings |", "|---|---|---|---|---|"]
    for s in sources:
        out.append(f"| {s.id} | {_cell(s.filename)} | {s.media_type} | `{s.sha256[:12]}` | {_cell('; '.join(s.warnings))} |")
    if coverage:
        out += ["", f"Source block coverage (verified citations): **{coverage['cited_ratio']:.0%}**", ""]
        out += ["| Block | Where | Kind | Status |", "|---|---|---|---|"]
        out += [f"| {r['block_id']} | {_cell(r['locator'])} | {r['kind']} | {r['status']} |" for r in coverage["blocks"]]
    out += ["", "## Activities and decisions", "", "| ID | Type | Label | Lane | Evidence status | Evidence |", "|---|---|---|---|---|---|"]
    for n in g.nodes:
        ev = "<br>".join(f"{'✔' if e.verified else '✖'} {e.block_id} ({_cell(e.locator)}): \"{_cell(e.quote[:140])}\"" for e in n.evidence)
        out.append(f"| {n.id} | {n.type.value} | {_cell(n.label)} | {_cell(n.lane or '')} | {n.evidence_status.value} | {ev} |")
    out += ["", "## Relationships", "", "| From | To | Condition | Evidence status | Evidence |", "|---|---|---|---|---|"]
    for e in g.edges:
        ev = "<br>".join(f"{'✔' if v.verified else '✖'} {v.block_id}: \"{_cell(v.quote[:120])}\"" for v in e.evidence)
        s, t = nm.get(e.source), nm.get(e.target)
        out.append(f"| {_cell(s.label if s else e.source)} | {_cell(t.label if t else e.target)} | {_cell(e.condition or '')} | {e.evidence_status.value} | {ev} |")
    out += ["", "## Validation findings", ""]
    out += [f"- **{f['severity']}** `{f['code']}`: {f['message']}" for f in findings] or ["- none"]
    out += ["", "## Open questions", ""]
    out += [f"- {q.question}" for q in g.open_questions] or ["- none"]
    out += ["", "## Review history", ""]
    out += [f"- rev {r.revision}: {r.decision.value} by {r.reviewer} at {r.at} {('- ' + r.comment) if r.comment else ''}" for r in g.review_history] or ["- not reviewed"]
    out += ["", "_A verified quote proves the text exists in the source, not that the model interpreted it correctly. "
            "Approval by a reviewer does not establish absolute truth._", ""]
    return "\n".join(out)
