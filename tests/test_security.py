"""Security hardening: safe XML parsing for Office files, automatic job expiry."""

import io
import time
import zipfile

from processai.ingest import ingest_files
from processai.orchestration.state import JobStore


def test_openpyxl_uses_defusedxml():
    from openpyxl.xml import DEFUSEDXML
    assert DEFUSEDXML is True


def _bomb_xlsx() -> bytes:
    from openpyxl import Workbook
    buf = io.BytesIO()
    Workbook().save(buf)
    src = zipfile.ZipFile(io.BytesIO(buf.getvalue()))
    out = io.BytesIO()
    bomb = ('<?xml version="1.0"?><!DOCTYPE lolz [<!ENTITY lol "lol">'
            + "".join(f'<!ENTITY lol{i} "{("&lol" + (str(i - 1) if i > 1 else "") + ";") * 10}">' for i in range(1, 9))
            + ']><worksheet xmlns="http://schemas.openxmlformats.org/spreadsheetml/2006/main"><sheetData><row r="1">'
            '<c r="A1" t="inlineStr"><is><t>&lol8;</t></is></c></row></sheetData></worksheet>')
    with zipfile.ZipFile(out, "w") as z:
        for item in src.infolist():
            data = bomb.encode() if item.filename == "xl/worksheets/sheet1.xml" else src.read(item.filename)
            z.writestr(item, data)
    return out.getvalue()


def test_xml_bomb_xlsx_rejected():
    t0 = time.time()
    try:
        res = ingest_files([("bomb.xlsx", _bomb_xlsx()), ("ok.txt", b"1. Do the thing.\n2. Finish.")])
        assert any("bomb.xlsx" in w and "skipped" in w for w in res.warnings)
    except Exception:
        pass
    assert time.time() - t0 < 10


def test_jobstore_expires():
    s = JobStore(max_jobs=8, ttl_s=1800)
    s.put("a", "k", 1)
    s._touched["a"] = 1000.0
    assert s.purge_expired(now=1000.0 + 1801) == 1
    assert s.get("a", "k") is None


def test_jobstore_keeps_fresh_jobs():
    s = JobStore(max_jobs=8, ttl_s=1800)
    s.put("a", "k", 1)
    assert s.purge_expired(now=time.time() + 60) == 0
    assert s.get("a", "k") == 1


def test_pipeline_forgets_previous_job_checkpoints():
    from processai.heuristic import HeuristicProvider
    from processai.pipeline import Pipeline
    p = Pipeline(HeuristicProvider())
    doc = [("a.txt", b"1. Receive request.\n2. Approve request.\n3. Close request.")]
    first = p.run(doc).job_id
    p.run(doc)
    saver = p.app.checkpointer
    assert not list(saver.list({"configurable": {"thread_id": first}}))


# ---- decompression bombs and oversized pictures ----------------------------------------------------------

def _zip_with(entries: dict[str, bytes]) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED) as z:
        for name, data in entries.items():
            z.writestr(name, data)
    return buf.getvalue()


def test_office_zip_bomb_rejected():
    from processai.ingest import check_zip_container
    bomb = _zip_with({"[Content_Types].xml": b"<x/>", "word/document.xml": b"\x00" * (40 * 1024 * 1024)})
    import pytest

    from processai.ingest import IngestError
    with pytest.raises(IngestError, match="too large when unpacked"):
        check_zip_container(bomb)
    many = _zip_with({f"f{i}.xml": b"x" for i in range(5001)})
    with pytest.raises(IngestError, match="too many parts"):
        check_zip_container(many)
    check_zip_container(_zip_with({"word/document.xml": b"<w/>" * 100}))  # normal file passes


def test_zip_bomb_docx_skipped_other_files_continue():
    bomb = _zip_with({"[Content_Types].xml": b"<x/>", "word/document.xml": b"\x00" * (40 * 1024 * 1024)})
    res = ingest_files([("bomb.docx", bomb), ("ok.txt", b"1. Do the thing.\n2. Finish.")])
    assert any(w.startswith("bomb.docx") and "too large when unpacked" in w for w in res.warnings)


def test_image_pixel_limit_enforced():
    from PIL import Image

    from processai import ingest
    buf = io.BytesIO()
    Image.new("1", (9000, 6000)).save(buf, "PNG")  # 54 MP, tiny file
    res = ingest_files([("huge.png", buf.getvalue()), ("ok.txt", b"1. Do it.")])
    assert 9000 * 6000 > ingest.MAX_IMAGE_PIXELS
    assert any(w.startswith("huge.png") and "too large" in w for w in res.warnings)


def test_pdf_render_scale_capped():
    from processai.ingest import MAX_RENDER_PIXELS, _render_scale
    assert _render_scale(612, 792, 1.5) == 1.5
    s = _render_scale(14400, 14400, 1.5)  # a 200-inch page
    assert (14400 * s) * (14400 * s) <= MAX_RENDER_PIXELS * 1.01


def test_streamlit_hides_error_details():
    import tomllib
    from pathlib import Path
    cfg = tomllib.loads((Path(__file__).resolve().parents[1] / ".streamlit" / "config.toml").read_text(encoding="utf-8"))
    assert cfg["client"]["showErrorDetails"] == "none"


def test_clear_button_resets_everything(monkeypatch):
    from pathlib import Path

    from streamlit.testing.v1 import AppTest

    import processai.provider as provider
    from processai.orchestration.state import STORE
    monkeypatch.setattr(provider, "ollama_status", lambda *a, **k: {"running": False, "models": []})
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=120).run()
    at.multiselect[0].select("employee_onboarding.txt").run()
    at.text_area[0].input("Show onboarding").run()
    next(b for b in at.button if b.label == "Generate flowchart").click().run()
    job = at.session_state["job_id"]
    assert STORE.get(job, "ingest") is not None
    next(b for b in at.button if b.label == "Clear").click().run()
    assert not at.exception
    assert STORE.get(job, "ingest") is None and "job_id" not in at.session_state
    assert at.multiselect[0].value == [] and at.text_area[0].value == ""
    assert next(b for b in at.button if b.label == "Generate flowchart").disabled


def test_invalid_xml_characters_never_reach_exports():
    # Hidden characters from PDFs (U+FFFE, control codes) made browsers reject the SVG download.
    import xml.dom.minidom

    from processai.exporters.bpmn import to_bpmn_xml
    from processai.exporters.bpmn_image import to_bpmn_svg
    from processai.render import render, to_dot
    from processai.schema import Edge, Node, ProcessGraph
    bad = "Check￾ the\x01 part￿\x0b"
    g = ProcessGraph(title=f"T{bad}", nodes=[Node(id="s", label="Start", type="start"), Node(id="a", label=bad, type="task"),
                                             Node(id="e", label="End", type="end")],
                     edges=[Edge(id="e1", source="s", target="a", condition=bad), Edge(id="e2", source="a", target="e")])
    for data in (render(to_dot(g), "svg"), to_bpmn_xml(g), to_bpmn_svg(g)):
        xml.dom.minidom.parseString(data)
        assert "Check the part".encode() in data
