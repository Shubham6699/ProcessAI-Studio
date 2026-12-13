"""A long (9-page) procedure PDF with offline rules: full labels, no hidden characters, headings are not steps,
BPMN always downloadable, every XML export is valid. Built by scripts/make_long_sample.py (fictional)."""

import re
import xml.dom.minidom

import pytest

from processai import SAMPLES_DIR
from processai.heuristic import HeuristicProvider
from processai.ingest import ingest_files
from processai.pipeline import Pipeline

PDF = SAMPLES_DIR / "engineering_change_procedure.pdf"


@pytest.fixture(scope="module")
def run():
    return Pipeline(HeuristicProvider()).run([(PDF.name, PDF.read_bytes())])


def test_hyphenation_marks_are_removed_and_words_joined():
    res = ingest_files([(PDF.name, PDF.read_bytes())])
    text = "\n".join(b.text for b in res.blocks)
    assert "￾" not in text and "﻿" not in text
    assert "management" in text and "interchangeability" in text


def test_every_step_becomes_a_box_with_its_full_words(run):
    g = run.graph
    labels = [n.label for n in g.nodes]
    assert all(lbl.strip() for lbl in labels)
    assert not any(lbl.endswith("…") for lbl in labels), [lbl for lbl in labels if lbl.endswith("…")]
    reviews = [lbl for lbl in labels if " reviews the " in lbl]
    assert len(reviews) == 24 and all(lbl.endswith("records the outcome in the change object") for lbl in reviews)
    assert any("closes the change notice once all affected items are released" in lbl for lbl in labels)


def test_numbered_section_headings_are_not_steps(run):
    labels = [n.label for n in run.graph.nodes]
    for heading in ("Change request intake", "Impact analysis", "Implementation planning"):
        assert not any(lbl.startswith(heading) for lbl in labels), heading


def test_check_whether_steps_become_decisions(run):
    decisions = [n.label for n in run.graph.nodes if n.type.value == "decision"]
    assert len(decisions) == 6
    assert all(re.search(r"affects form, fit or function\?$", d) for d in decisions), decisions


def test_bpmn_is_always_in_the_downloads(run):
    for key in ("bpmn", "bpmn_svg", "bpmn_png", "bpmn_pdf", "svg", "pdf", "png"):
        assert key in run.exports, key


def test_xml_exports_are_valid(run):
    for key in ("svg", "bpmn", "bpmn_svg"):
        xml.dom.minidom.parseString(run.exports[key])


def test_bpmn_downloadable_even_when_the_flow_is_ambiguous():
    # BPMN used to be withheld when a task had two plain outgoing arrows. Keep it, with the reasons shown.
    import json

    from processai.provider import MockProvider
    from tests.test_pipeline_llm import FILES, good_extraction
    d = json.loads(good_extraction())
    d["edges"].append({"source": "n1", "target": "n5"})  # Receive invoice -> two plain arrows
    r = Pipeline(MockProvider([json.dumps(d)] * 4)).run(FILES)
    assert r.state["bpmn_blockers"]
    assert {"bpmn", "bpmn_svg", "bpmn_png", "bpmn_pdf"} <= set(r.exports)


def test_pictures_show_whole_labels(run):
    # Boxes grow to fit their text: no label is cut off with "…" in the flowchart or the BPMN picture.
    for key in ("svg", "bpmn_svg"):
        assert "…".encode() not in run.exports[key], key
    assert b"records the outcome in the change object" in run.exports["bpmn_svg"].replace(b"\n", b" ") or \
        b"change object" in run.exports["bpmn_svg"]
