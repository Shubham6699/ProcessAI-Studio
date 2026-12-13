"""Old Office formats (.doc, .xls, .ppt) read offline with small pure-Python readers."""

from pathlib import Path

import pytest

from processai.formats import legacy
from processai.ingest import ingest_files

FX = Path(__file__).parent / "fixtures" / "legacy"


@pytest.fixture(autouse=True)
def no_libreoffice(monkeypatch):
    monkeypatch.setattr(legacy, "find_soffice", lambda: None)


def test_doc_text():
    text = legacy.read_doc((FX / "sop.doc").read_bytes())
    assert "Inspect the laptop for physical damage." in text
    assert "Prüfung der Geräte" in text


def test_xls_rows():
    sheets = legacy.read_xls((FX / "routes.xls").read_bytes())
    name, rows = sheets[0]
    assert name == "Routes"
    assert rows[1] == "Receive order | Check stock" and "Check stock | Ship order | in stock" in rows


def test_ppt_slides():
    slides = legacy.read_ppt((FX / "deck.ppt").read_bytes())
    joined = "\n".join(slides)
    assert "Hand over laptop." in joined and "Send welcome e-mail." in joined
    assert len(slides) == 2


def test_corrupt_doc_skipped():
    res = ingest_files([("broken.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)), ("ok.txt", b"1. Do it.")])
    assert any(w.startswith("broken.doc") and "skipped" in w for w in res.warnings)


def test_libreoffice_used_when_present(monkeypatch):
    calls = []

    def fake_convert(data, ext):
        calls.append(ext)
        return None  # conversion failed -> fall back to the built-in reader

    monkeypatch.setattr(legacy, "find_soffice", lambda: "/fake/soffice")
    monkeypatch.setattr(legacy, "libreoffice_convert", fake_convert)
    res = ingest_files([("sop.doc", (FX / "sop.doc").read_bytes())])
    assert calls == [".doc"]
    assert any("Inspect the laptop" in b.text for b in res.blocks)


def test_doc_sop_offline_flowchart():
    from processai.heuristic import HeuristicProvider
    from processai.pipeline import Pipeline
    r = Pipeline(HeuristicProvider()).run([("sop.doc", (FX / "sop.doc").read_bytes())])
    labels = " ".join(n.label.lower() for n in r.graph.nodes)
    assert "inspect" in labels and "repair" in labels
    assert any(n.type == "decision" for n in r.graph.nodes)


def test_real_libreoffice_conversion_if_installed(monkeypatch):
    monkeypatch.undo()  # use the real finder
    if not legacy.find_soffice():
        pytest.skip("LibreOffice not installed")
    out = legacy.libreoffice_convert((FX / "sop.doc").read_bytes(), ".doc")
    assert out and out.startswith(b"PK")


def test_damaged_file_message_is_plain():
    res = ingest_files([("broken.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)), ("ok.txt", b"1. Do it.")])
    w = next(w for w in res.warnings if w.startswith("broken.doc"))
    assert "Couldn't read broken.doc" in w and "damaged" in w and "Error" not in w


def test_damaged_doc_not_sent_to_libreoffice(monkeypatch):
    calls = []
    monkeypatch.setattr(legacy, "find_soffice", lambda: "/fake/soffice")
    monkeypatch.setattr(legacy, "libreoffice_convert", lambda data, ext: calls.append(ext) or b"PK garbage")
    res = ingest_files([("broken.doc", b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1" + bytes(600)), ("ok.txt", b"1. Do it.")])
    assert calls == []
    assert any("Couldn't read broken.doc" in w and "damaged" in w for w in res.warnings)
    assert not any(b.source_id == "S1" for b in res.blocks)


def test_wrong_inner_stream_is_damaged():
    # a valid OLE container that is not a Word document (here: the .xls fixture renamed .doc)
    res = ingest_files([("renamed.doc", (FX / "routes.xls").read_bytes()), ("ok.txt", b"1. Do it.")])
    assert any("Couldn't read renamed.doc" in w for w in res.warnings)
