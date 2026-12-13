"""Headless UI smoke test with Streamlit's AppTest (offline engine, no key needed)."""

from pathlib import Path

import pytest

from processai.render import graphviz_available

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402


@pytest.mark.skipif(not graphviz_available(), reason="Graphviz not installed")
def test_upload_generate_approve(monkeypatch):
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=120).run()
    assert not at.exception
    at.multiselect[0].select("equipment_return_sop.pdf").run()
    at.button[0].click().run()
    assert not at.exception
    assert any("DRAFT" in w.value for w in at.warning)
    next(t for t in at.text_input if t.label == "Reviewer name").input("Reviewer").run()
    assert any("Flow check" in m.value for m in at.markdown)
    next(b for b in at.button if b.label == "✅ Approve").click().run()
    assert not at.exception
    assert any("APPROVED by Reviewer" in s.value for s in at.success)
