import io
import json
import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

from processai.compact import Extraction, XEdge, XNode, extraction_to_graph, make_chunks, parse_extraction
from processai.evidence import verify_graph
from processai.heuristic import HeuristicProvider
from processai.ingest import IngestError, ingest_files, safe_filename
from processai.merge import merge_graphs, normalize_structure
from processai.pipeline import Pipeline
from processai.render import graphviz_available, render, to_dot
from processai.schema import Edge, EvidenceStatus, Node, NodeType, ProcessGraph, SourceBlock
from processai.validate import bpmn_blockers, validate_graph

SAMPLES = Path(__file__).resolve().parents[1] / "samples"
needs_dot = pytest.mark.skipif(not graphviz_available(), reason="Graphviz not installed")


def sample(name):
    return (name, (SAMPLES / name).read_bytes())


def codes(findings):
    return {f["code"] for f in findings}


# ---- ingestion -------------------------------------------------------------------

def test_ingest_pdf_text_pages():
    res = ingest_files([sample("equipment_return_sop.pdf")])
    assert len(res.sources) == 1 and not res.warnings
    locs = [b.locator for b in res.blocks]
    assert any(loc.startswith("page 1") for loc in locs) and any(loc.startswith("page 2") for loc in locs)
    assert "warranty" in " ".join(b.text for b in res.blocks)


def test_blueprint_pdf_keeps_text_and_drawing_image():
    res = ingest_files([sample("inspection_cell_blueprint.pdf")])
    kinds = [b.kind for b in res.blocks]
    assert "text" in kinds and "image" in kinds
    assert "CMM MEASUREMENT" in " ".join(b.text for b in res.blocks)


def test_ingest_docx_csv_txt_png():
    res = ingest_files([sample("purchase_request_policy.docx"), sample("order_fulfilment_routes.csv"),
                        sample("employee_onboarding.txt"), sample("incident_triage_flowchart.png")])
    kinds = {b.source_id: b.kind for b in res.blocks}
    assert kinds["S2"] == "table" and kinds["S4"] == "image"
    assert len(res.images) == 1


def test_ingest_xlsx_and_pptx():
    import openpyxl
    from pptx import Presentation
    from pptx.util import Inches

    wb = openpyxl.Workbook()
    ws = wb.active
    ws.title = "Routes"
    ws.append(["Step", "Activity", "Next"])
    ws.append([1, "Open ticket", 2])
    ws.append([2, "Close ticket", "end"])
    xb = io.BytesIO()
    wb.save(xb)
    prs = Presentation()
    s = prs.slides.add_slide(prs.slide_layouts[5])
    s.shapes.title.text = "Release process"
    s.shapes.add_textbox(Inches(1), Inches(2), Inches(5), Inches(1)).text_frame.text = "1. Build artifact\n2. Deploy to staging"
    pb = io.BytesIO()
    prs.save(pb)
    res = ingest_files([("routes.xlsx", xb.getvalue()), ("deck.pptx", pb.getvalue())])
    text = " ".join(b.text for b in res.blocks)
    assert "Open ticket" in text and "Deploy to staging" in text
    assert any("sheet Routes" in b.locator for b in res.blocks)
    assert any(b.locator == "slide 1" for b in res.blocks)


def test_signature_mismatch_is_reported_not_fatal():
    res = ingest_files([("fake.pdf", b"not a pdf at all"), sample("employee_onboarding.txt")])
    assert any("does not match" in w for w in res.warnings)
    assert len(res.sources) == 2


def test_budgets_and_unsupported():
    with pytest.raises(IngestError):
        ingest_files([])
    with pytest.raises(IngestError):
        ingest_files([(f"f{i}.txt", b"x") for i in range(21)])
    with pytest.raises(IngestError):  # nothing readable at all
        ingest_files([("virus.exe", b"MZ....")])


def test_safe_filename():
    assert safe_filename("../../etc/passwd") == "passwd"
    assert safe_filename("C:\\Users\\me\\a<b>.pdf") == "a_b_.pdf"


def test_scanned_pdf_page_kept_as_image():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (300, 400), "white").save(buf, format="PDF")
    res = ingest_files([("scan.pdf", buf.getvalue())])
    assert res.blocks[0].kind == "image"
    assert any("little or no text" in w for w in res.warnings)


# ---- offline engine --------------------------------------------------------------

def run_offline(*names, **kw):
    return Pipeline(HeuristicProvider()).run([sample(n) for n in names], **kw)


def test_offline_sop_structure():
    r = run_offline("equipment_return_sop.pdf")
    g = r.graph
    labels = {n.label for n in g.nodes}
    assert "Issue a return authorization number (RMA)" in labels
    assert sum(n.type == NodeType.DECISION for n in g.nodes) == 2
    nm = g.node_map()
    # loop back: repair workshop returns to inspection (step 5)
    assert any(nm[e.source].label.startswith("Send it to the repair") and nm[e.target].label.startswith("Inspect") for e in g.edges)
    assert not [f for f in r.findings if f["severity"] == "error"]
    assert all(n.evidence_status in (EvidenceStatus.SUPPORTED, EvidenceStatus.DERIVED) for n in g.nodes)


def test_offline_route_table():
    g = run_offline("order_fulfilment_routes.csv").graph
    nm = g.node_map()
    conds = {(nm[e.source].label, e.condition) for e in g.edges if e.condition}
    assert ("Is the item in stock?", "yes") in conds and ("Is the item in stock?", "no") in conds
    lanes = {n.lane for n in g.nodes if n.lane}
    assert {"Sales", "Warehouse", "Logistics"} <= lanes


def test_offline_unreadable_image_raises_question_not_invention():
    from PIL import Image

    buf = io.BytesIO()
    Image.new("RGB", (200, 120), "white").save(buf, format="PNG")
    r = Pipeline(HeuristicProvider()).run([("blank.png", buf.getvalue())])
    assert not [n for n in r.graph.nodes if n.type == NodeType.TASK]
    assert r.graph.open_questions


# ---- evidence & validation -------------------------------------------------------

def _block(text="Approve the invoice. Pay the supplier."):
    return {"B1": SourceBlock(id="B1", source_id="S1", locator="page 1", text=text, char_count=len(text))}


def _graph(nodes, edges):
    return ProcessGraph(nodes=nodes, edges=edges)


def test_quote_verification():
    from processai.schema import Evidence

    g = _graph([Node(id="s", label="Start", type=NodeType.START),
                Node(id="a", label="Approve invoice", evidence=[Evidence(block_id="B1", quote="approve  the INVOICE")]),
                Node(id="b", label="Wire money abroad", evidence=[Evidence(block_id="B1", quote="wire money to offshore account")]),
                Node(id="e", label="End", type=NodeType.END)],
               [Edge(id="1", source="s", target="a"), Edge(id="2", source="a", target="b"), Edge(id="3", source="b", target="e")])
    v = verify_graph(g, _block())
    st = {n.id: n.evidence_status for n in v.nodes}
    assert st["a"] == EvidenceStatus.SUPPORTED
    assert st["b"] == EvidenceStatus.UNKNOWN
    assert st["s"] == EvidenceStatus.DERIVED
    assert "quote_not_found" in codes(validate_graph(v, _block()))


def test_structural_validation():
    g = _graph([Node(id="a", label="A"), Node(id="b", label="B"), Node(id="d", label="Ok?", type=NodeType.DECISION),
                Node(id="e", label="End", type=NodeType.END), Node(id="z", label="Orphan")],
               [Edge(id="1", source="a", target="d"), Edge(id="2", source="d", target="b"),
                Edge(id="3", source="b", target="ghost"), Edge(id="4", source="b", target="e"), Edge(id="5", source="b", target="a")])
    c = codes(validate_graph(g))
    assert {"no_start", "dangling_edge", "decision_single_branch", "implicit_branching", "no_path_to_end"} <= c


def test_normalize_adds_derived_start_end():
    g = normalize_structure(_graph([Node(id="a", label="A"), Node(id="b", label="B")], [Edge(id="1", source="a", target="b")]))
    types = {n.type for n in g.nodes}
    assert NodeType.START in types and NodeType.END in types
    assert not [f for f in validate_graph(g) if f["severity"] == "error"]


def test_merge_deduplicates_similar_activities():
    p1 = _graph([Node(id="x1", label="Inspect the equipment"), Node(id="x2", label="Log RMA")], [Edge(id="e", source="x2", target="x1")])
    p2 = _graph([Node(id="y1", label="Inspect equipment"), Node(id="y2", label="Issue credit note")], [Edge(id="e", source="y1", target="y2")])
    m = merge_graphs([p1, p2])
    assert len(m.nodes) == 3
    assert {(e.source, e.target) for e in m.edges} == {("x2", "x1"), ("x1", "y2")}


# ---- rendering & export ---------------------------------------------------------

def test_dot_escaping_blocks_injection():
    g = _graph([Node(id='a"; evil', label='Say "hi" \\ } digraph x {')], [])
    dot = to_dot(g)
    assert '\\"hi\\"' in dot and 'a\\"; evil' in dot


@needs_dot
def test_render_formats():
    dot = to_dot(run_offline("employee_onboarding.txt").graph)
    assert render(dot, "pdf").startswith(b"%PDF")
    assert b"<svg" in render(dot, "svg")
    assert render(dot, "png").startswith(b"\x89PNG")


@needs_dot
def test_bpmn_export_is_consistent():
    r = run_offline("purchase_request_policy.docx")
    xml = r.exports["bpmn"]
    root = ET.fromstring(xml)
    ns = {"bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL", "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI"}
    proc = root.find("bpmn:process", ns)
    ids = {el.get("id") for el in proc}
    flows = proc.findall("bpmn:sequenceFlow", ns)
    assert flows and all(f.get("sourceRef") in ids and f.get("targetRef") in ids for f in flows)
    assert len(proc.findall("bpmn:exclusiveGateway", ns)) == 2
    shapes = {sh.get("bpmnElement") for sh in root.findall(".//bpmndi:BPMNShape", ns)}
    node_ids = {el.get("id") for el in proc if el.tag.split("}")[1] not in ("sequenceFlow", "laneSet", "documentation")}
    assert len(node_ids) == len(r.graph.nodes) and node_ids <= shapes


def test_bpmn_blocked_for_ambiguous_graph():
    g = normalize_structure(_graph([Node(id="a", label="A"), Node(id="b", label="B"), Node(id="c", label="C")],
                                   [Edge(id="1", source="a", target="b"), Edge(id="2", source="a", target="c")]))
    f = validate_graph(g)
    assert bpmn_blockers(g, f)


@needs_dot
def test_exports_and_report():
    r = run_offline("equipment_return_sop.pdf")
    ex = r.exports
    assert {"pdf", "svg", "png", "json", "report_md", "bpmn"} <= set(ex)
    data = json.loads(ex["json"])
    assert data["schema_version"] == "0.4.0" and data["review_status"] == "draft"
    assert "Evidence report" in ex["report_md"].decode()


# ---- chunking & compact schema --------------------------------------------------

def test_chunking_never_drops_blocks():
    blocks = [SourceBlock(id=f"B{i}", source_id="S1", locator=f"p{i}", text="x" * 1000, char_count=1000) for i in range(50)]
    chunks = make_chunks(blocks, max_chars=8000)
    assert len(chunks) > 1
    assert [b for c in chunks for b in c.block_ids] == [b.id for b in blocks]


def test_parse_extraction_tolerates_fences():
    x = parse_extraction('Here you go:\n```json\n{"title": "T", "nodes": [], "edges": [], "open_questions": []}\n```')
    assert x.title == "T"


def test_extraction_prefix_keeps_existing_ids():
    x = Extraction(nodes=[XNode(id="n1", label="New step", type="task")], edges=[XEdge(source="old7", target="n1")])
    g = extraction_to_graph(x, {}, prefix="C2", keep_ids={"old7"})
    assert g.nodes[0].id == "C2_n1" and g.edges[0].source == "old7"


# ---- offline diagrams and fallbacks ----------------------------------------------

from processai import diagram  # noqa: E402

needs_cv = pytest.mark.skipif(not diagram.available(), reason="OpenCV not installed")
needs_ocr = pytest.mark.skipif(not (diagram.available() and diagram.ocr_available()), reason="OCR not installed")


def _edges_by_label(g):
    nm = g.node_map()
    return {(nm[e.source].label, nm[e.target].label, e.condition or "") for e in g.edges}


@needs_cv
def test_offline_blueprint_pdf_reads_stations_and_arrows():
    g = run_offline("inspection_cell_blueprint.pdf").graph
    labels = [n.label for n in g.nodes]
    assert any(lbl.startswith("CMM Measurement") for lbl in labels)
    assert not any(lbl.startswith("Notes") for lbl in labels)  # annotation box is not a step
    edges = _edges_by_label(g)
    assert any(s.startswith("Result of CMM") and t.startswith("Packing") and c == "PASS" for s, t, c in edges)
    assert any(s.startswith("Result of CMM") and t.startswith("Rework") and c == "FAIL" for s, t, c in edges)
    assert any(t.startswith("Visual Inspection") and "rework" in c for s, t, c in edges)  # loop back
    # labels come from the PDF text layer, so their quotes are verified
    assert all(n.evidence_status in (EvidenceStatus.SUPPORTED, EvidenceStatus.DERIVED) for n in g.nodes)


@needs_ocr
def test_offline_flowchart_image_via_ocr():
    r = run_offline("incident_triage_flowchart.png")
    g = r.graph
    edges = _edges_by_label(g)
    assert ("Is it critical?", "Page on-call engineer", "yes") in edges
    assert ("Is it critical?", "Add to support queue", "no") in edges
    assert any(f["code"] == "visual_evidence_unverified" for f in r.findings)
    assert not [f for f in r.findings if f["severity"] == "error"]


@needs_ocr
def test_offline_blueprint_image_via_ocr():
    g = run_offline("inspection_cell_blueprint.png").graph
    edges = _edges_by_label(g)
    assert any(c == "PASS" and t.startswith("Packing") for s, t, c in edges)
    assert any(c == "SCRAP" and t.startswith("Quarantine") for s, t, c in edges)


def test_offline_prose_gives_proposed_sequence():
    text = ("Our warehouse policy. The clerk must scan every parcel on arrival. "
            "Damaged parcels should be photographed. Store the parcel on the inbound shelf. "
            "Notify the buyer once the parcel is stored.")
    r = Pipeline(HeuristicProvider()).run([("policy.txt", text.encode())])
    g = r.graph
    assert len([n for n in g.nodes if n.type == NodeType.TASK]) >= 3
    assert all(e.evidence_status == EvidenceStatus.PROPOSED for e in g.edges)
    assert any("PROPOSED sequence" in q.question for q in g.open_questions)
    assert not [f for f in r.findings if f["severity"] == "error"]


def test_offline_plain_table_gives_proposed_sequence():
    csv = b"Phase,Owner\nCollect requirements,PM\nBuild prototype,Engineering\nRun user test,UX\n"
    g = Pipeline(HeuristicProvider()).run([("plan.csv", csv)]).graph
    assert [n.label for n in g.nodes if n.type == NodeType.TASK] == ["Collect requirements", "Build prototype", "Run user test"]


def test_ocr_spacing_fix():
    assert diagram.fix_spacing("4PACKING") == "4 PACKING"
    assert diagram.fix_spacing("Unloadpallets,scan").startswith(("Unload pallets, scan", "Unloadpallets, scan"))


def test_cross_document_contradiction_is_flagged():
    r = run_offline("equipment_return_sop.pdf", "equipment_return_checklist.txt")
    g = r.graph
    conflicting = {n.label for n in g.nodes if n.evidence_status == EvidenceStatus.CONFLICTING}
    assert "Issue a credit note to the customer" in conflicting
    assert any("Sources disagree" in q.question for q in g.open_questions)
    assert r.state["flow_check"]["verdict"] == "NO"
    # agreeing steps get a second, independent citation
    recv = next(n for n in g.nodes if n.label.startswith("Receive the returned equipment"))
    assert {e.block_id.split("-")[0] for e in recv.evidence} == {"S1", "S2"}


def test_flow_check_yes_for_clean_sop():
    from processai.flowcheck import flow_check

    r = run_offline("equipment_return_sop.pdf")
    fc = r.state["flow_check"]
    assert fc["verdict"] == "YES" and all(c["passed"] for c in fc["checks"])
    assert "Flow check: YES" in r.exports["report_md"].decode() or "Flow check: **YES**" in r.exports["report_md"].decode()
    broken = r.graph.model_copy(deep=True)
    broken.edges = broken.edges[1:]
    assert flow_check(broken, validate_graph(broken))["verdict"] == "NO"


# ---- BPMN diagram layout -------------------------------------------------------

BPMN_NS = {"bpmn": "http://www.omg.org/spec/BPMN/20100524/MODEL", "bpmndi": "http://www.omg.org/spec/BPMN/20100524/DI",
           "dc": "http://www.omg.org/spec/DD/20100524/DC", "di": "http://www.omg.org/spec/DD/20100524/DI"}


def _bpmn_geometry(xml: bytes):
    root = ET.fromstring(xml)
    proc = root.find("bpmn:process", BPMN_NS)
    flow_ids = {el.get("id") for el in proc if el.tag.split("}")[1] not in ("sequenceFlow", "laneSet", "documentation")}
    boxes = {}
    for sh in root.iter(f"{{{BPMN_NS['bpmndi']}}}BPMNShape"):
        b = sh.find("dc:Bounds", BPMN_NS)
        boxes[sh.get("bpmnElement")] = tuple(float(b.get(k)) for k in ("x", "y", "width", "height"))
    edges = {ed.get("bpmnElement"): [(float(w.get("x")), float(w.get("y"))) for w in ed.findall("di:waypoint", BPMN_NS)]
             for ed in root.iter(f"{{{BPMN_NS['bpmndi']}}}BPMNEdge")}
    return root, proc, flow_ids, boxes, edges


@pytest.mark.parametrize("name", ["purchase_request_policy.docx", "order_fulfilment_routes.csv",
                                  "employee_onboarding.txt", "equipment_return_sop.pdf"])
def test_bpmn_layout_has_lanes_and_no_overlaps(name):
    r = run_offline(name)
    root, proc, flow_ids, boxes, edges = _bpmn_geometry(r.exports["bpmn"])
    nodes = {i: boxes[i] for i in flow_ids}
    assert len(nodes) == len(r.graph.nodes)
    items = sorted(nodes.items())
    for i, (a, (ax, ay, aw, ah)) in enumerate(items):  # no two shapes overlap
        for b, (bx, by, bw, bh) in items[i + 1:]:
            assert ax + aw <= bx or bx + bw <= ax or ay + ah <= by or by + bh <= ay, f"{a} overlaps {b}"
    flows = {f.get("id"): f for f in proc.findall("bpmn:sequenceFlow", BPMN_NS)}
    for fid, pts in edges.items():  # arrows are orthogonal and never cut through a third shape
        assert len(pts) >= 2
        f = flows[fid]
        for (x1, y1), (x2, y2) in zip(pts, pts[1:]):
            assert abs(x1 - x2) < 1 or abs(y1 - y2) < 1, f"{fid} has a diagonal segment"
            for nid, (x, y, w, h) in nodes.items():
                if nid in (f.get("sourceRef"), f.get("targetRef")):
                    continue
                inside = min(x1, x2) < x + w and max(x1, x2) > x and min(y1, y2) < y + h and max(y1, y2) > y
                assert not inside, f"{fid} crosses {nid}"
    lanes = proc.findall("bpmn:laneSet/bpmn:lane", BPMN_NS)
    if any(n.lane for n in r.graph.nodes if n.type == NodeType.TASK):
        assert lanes and root.find("bpmn:collaboration/bpmn:participant", BPMN_NS) is not None
        refs = [ref.text for ln in lanes for ref in ln.findall("bpmn:flowNodeRef", BPMN_NS)]
        assert sorted(refs) == sorted(flow_ids)  # every node in exactly one lane
        for ln in lanes:
            lx, ly, lw, lh = boxes[ln.get("id")]
            for ref in ln.findall("bpmn:flowNodeRef", BPMN_NS):
                x, y, w, h = nodes[ref.text]
                assert lx <= x and x + w <= lx + lw and ly <= y and y + h <= ly + lh, f"{ref.text} outside {ln.get('name')}"


def test_purchase_bpmn_has_one_lane_per_role():
    r = run_offline("purchase_request_policy.docx")
    root, proc, *_ = _bpmn_geometry(r.exports["bpmn"])
    names = [ln.get("name") for ln in proc.findall("bpmn:laneSet/bpmn:lane", BPMN_NS)]
    roles = {n.lane for n in r.graph.nodes if n.lane}
    assert set(names) == roles and len(names) == len(roles) >= 3


def test_bpmn_viewer_page_is_safe():
    from processai.exporters.bpmn_viewer import viewer_html

    page = viewer_html(b'<?xml version="1.0"?><x name="&lt;/script&gt;</script><script>alert(1)</script>"/>')
    assert page.count("</script>") == 2 and "</script><script>alert" not in page  # payload stays inside a JS string
    assert "<script src=" not in page  # viewer library is inlined, nothing is fetched


# ---- flow check: image-read evidence ---------------------------------------------

@needs_ocr
def test_image_flow_needs_visual_check_then_human_confirms():
    pipe = Pipeline(HeuristicProvider())
    job = None
    for node, upd in pipe.stream([sample("incident_triage_flowchart.png")], interactive=True):
        if node == "__job__":
            job = upd["job_id"]
    r = pipe.result(job)
    fc = r.state["flow_check"]
    assert fc["verdict"] == "NEEDS VISUAL CHECK"
    assert {c["status"] for c in fc["checks"]} == {"pass", "visual"}
    assert "NEEDS VISUAL CHECK" in r.exports["report_md"].decode()
    r = pipe.review(job, "approve", reviewer="Dana")  # must confirm the visual comparison first
    assert r.interrupted and any("source image" in e["message"] for e in r.errors)
    r = pipe.review(job, "approve", reviewer="Dana", visual_confirmed=True)
    fc = r.state["flow_check"]
    assert r.graph.review_status.value == "approved"
    assert fc["verdict"] == "YES" and "confirmed by Dana" in fc["summary"]
    assert any(c["status"] == "confirmed" for c in fc["checks"])


def test_start_and_end_arrows_are_structural():
    from processai.flowcheck import flow_check

    r = run_offline("equipment_return_sop.pdf")
    g = r.graph.model_copy(deep=True)
    nm = g.node_map()
    for e in g.edges:
        if nm[e.source].type == NodeType.START or nm[e.target].type == NodeType.END:
            e.evidence, e.evidence_status = [], EvidenceStatus.UNKNOWN
    assert flow_check(g, validate_graph(g))["verdict"] == "YES"


def test_text_gaps_still_say_no_even_with_images():
    from processai.flowcheck import flow_check

    r = run_offline("equipment_return_sop.pdf")
    g = r.graph.model_copy(deep=True)
    step = next(n for n in g.nodes if n.type == NodeType.TASK)
    step.evidence, step.evidence_status = [], EvidenceStatus.UNKNOWN
    findings = validate_graph(g) + [{"severity": "info", "code": "visual_evidence_unverified", "message": "", "element_ids": ["zzz"]}]
    assert flow_check(g, findings)["verdict"] == "NO"


def test_bpmn_pictures_match_the_bpmn_model():
    r = run_offline("purchase_request_policy.docx")
    ex = r.exports
    assert ex["bpmn_png"][:8] == b"\x89PNG\r\n\x1a\n" and ex["bpmn_pdf"][:5] == b"%PDF-"
    svg = ET.fromstring(ex["bpmn_svg"])
    text = " ".join(t.text or "" for t in svg.iter("{http://www.w3.org/2000/svg}text"))
    for lane in ("Requester", "Line Manager", "Procurement", "Finance"):
        assert lane in text
    assert "Notify the requester" in text and "DRAFT" in text
    # same geometry as the .bpmn DI: one rounded task rect per task
    from processai.exporters.bpmn import compute_layout

    lay = compute_layout(r.graph)
    tasks = [n for n in r.graph.nodes if n.type == NodeType.TASK]
    rects = [el for el in svg.iter("{http://www.w3.org/2000/svg}rect") if el.get("rx") == "10"]
    assert len(rects) == len(tasks)
    xs = sorted(round(float(el.get("x"))) for el in rects)
    assert xs == sorted(round(lay["boxes"][n.id][0]) for n in tasks)


def test_long_labels_are_shortened_with_full_text_kept():
    from processai.exporters.bpmn import MAX_NAME, short_label, to_bpmn_xml

    long = "Verify " + "the supplier contract terms and conditions " * 10  # run-on text beyond MAX_NAME
    assert len(short_label(long)) <= MAX_NAME and short_label(long).endswith("…")
    g = normalize_structure(_graph([Node(id="a", label=long)], []))
    root = ET.fromstring(to_bpmn_xml(g))
    task = next(el for el in root.iter(f"{{{BPMN_NS['bpmn']}}}task"))
    assert task.get("name") == short_label(long)
    assert task.find("bpmn:documentation", BPMN_NS).text.startswith(" ".join(long.split()))


def test_merge_keeps_similar_steps_of_one_section_apart():
    # Two different steps that share most words ("reviews the X for completeness ...") are not duplicates.
    from processai.merge import merge_graphs
    from processai.schema import Node, ProcessGraph
    long = "The Design Engineer reviews the {} for completeness, verifies that the configuration items are attached"
    p1 = ProcessGraph(title="t", nodes=[Node(id="a", label=long.format("drawing revision"), type="task"),
                                        Node(id="b", label=long.format("tooling change"), type="task"),
                                        Node(id="c", label="Continue with step 4", type="task"),
                                        Node(id="d", label="Continue with step 9", type="task")])
    assert len(merge_graphs([p1]).nodes) == 4
    p2 = ProcessGraph(title="t", nodes=[Node(id="x", label=long.format("tooling changes"), type="task"),
                                        Node(id="y", label="Continue with step 5", type="task")])
    merged = merge_graphs([p1, p2])
    assert len(merged.nodes) == 5  # "tooling changes" is the same step seen again in the next section


def test_empty_box_keeps_empty_but_says_why():
    from processai.merge import EMPTY_LABEL, normalize_structure
    from processai.render import to_dot
    from processai.schema import Edge, Node, ProcessGraph
    g = ProcessGraph(title="t", nodes=[Node(id="s", label="Start", type="start"), Node(id="a", label="\uf0b7 \u200b", type="task"),
                                       Node(id="e", label="End", type="end")],
                     edges=[Edge(id="e1", source="s", target="a"), Edge(id="e2", source="a", target="e")])
    out = normalize_structure(g)
    a = out.node_map()["a"]
    assert a.label == EMPTY_LABEL and "no text" in EMPTY_LABEL.lower()
    assert any("a" in q.related_ids and "no text" in q.question.lower() for q in out.open_questions)
    assert EMPTY_LABEL in to_dot(out).replace("\\n", " ")
