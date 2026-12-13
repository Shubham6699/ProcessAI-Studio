"""Scanned documents: pages without a text layer are read with offline OCR and processed like text."""

import io

import pytest

from processai import SAMPLES_DIR
from processai.diagram import ocr_available
from processai.heuristic import HeuristicProvider
from processai.ingest import ingest_files
from processai.pipeline import Pipeline

MARKER = "(recognized text, please check)"
needs_ocr = pytest.mark.skipif(not ocr_available(), reason="OCR not installed")


def _scan():
    return ("equipment_return_sop_scanned.pdf", (SAMPLES_DIR / "equipment_return_sop_scanned.pdf").read_bytes())


@needs_ocr
def test_scanned_pdf_becomes_text():
    res = ingest_files([_scan()])
    ocr = [b for b in res.blocks if b.kind == "ocr"]
    assert ocr and "return authorization" in " ".join(b.text for b in ocr).lower()
    assert ocr[0].locator == f"scanned page 1 {MARKER}"


@needs_ocr
def test_scanned_sop_offline_flowchart():
    typed = Pipeline(HeuristicProvider()).run([("sop.pdf", (SAMPLES_DIR / "equipment_return_sop.pdf").read_bytes())])
    scanned = Pipeline(HeuristicProvider()).run([_scan()])
    want = {n.label.lower()[:25] for n in typed.graph.nodes if n.type.value == "task"}
    got = {n.label.lower()[:25] for n in scanned.graph.nodes if n.type.value == "task"}
    assert len(want & got) >= 0.8 * len(want)
    assert sum(n.type.value == "decision" for n in scanned.graph.nodes) >= 2


@needs_ocr
def test_ocr_evidence_marker_and_visual_check():
    r = Pipeline(HeuristicProvider()).run([_scan()])
    blocks = r.ingest.block_map()
    locs = {blocks[ev.block_id].locator for n in r.graph.nodes for ev in n.evidence if ev.block_id in blocks}
    assert locs and all(MARKER in loc for loc in locs)
    assert r.state["flow_check"]["verdict"] != "YES"  # a person must compare with the scan


@needs_ocr
def test_photo_of_document_read_as_text():
    import pypdfium2 as pdfium
    page = pdfium.PdfDocument(str(SAMPLES_DIR / "equipment_return_sop.pdf"))[0]
    buf = io.BytesIO()
    page.render(scale=2).to_pil().convert("RGB").save(buf, "JPEG", quality=85)
    res = ingest_files([("photo.jpg", buf.getvalue())])
    assert any(b.kind == "ocr" for b in res.blocks)


@needs_ocr
def test_flowchart_image_not_treated_as_text_page():
    res = ingest_files([("f.png", (SAMPLES_DIR / "incident_triage_flowchart.png").read_bytes())])
    assert not any(b.kind == "ocr" for b in res.blocks)
