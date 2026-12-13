"""Offline mode must never load anything from the internet."""

import re
from pathlib import Path

from processai.exporters.bpmn_viewer import viewer_html

ROOT = Path(__file__).resolve().parents[1]
# Tags/CSS that make the browser fetch something. (Plain hyperlinks, like the required bpmn.io credit, are fine.)
REMOTE_LOAD = re.compile(r"""<(?:script|img|iframe)[^>]+src\s*=\s*["']?\s*(?:https?:)?//|<link[^>]+href\s*=\s*["']?\s*(?:https?:)?//|url\(\s*["']?(?:https?:)?//|@import""", re.I)


def test_viewer_has_no_remote_urls():
    html = viewer_html('<?xml version="1.0"?><definitions/>')
    assert not REMOTE_LOAD.search(html)
    assert "BpmnJS" in html  # the viewer library itself is inlined


def test_app_source_has_no_cdn():
    files = [ROOT / "app.py", *(ROOT / "processai").rglob("*.py")]
    for f in files:
        text = f.read_text(encoding="utf-8")
        assert not re.search(r"unpkg\.com|jsdelivr|cdnjs|ajax\.googleapis", text), f


def test_app_avoids_deprecated_components_html():
    # st.components.v1.html is deprecated; the app must prefer st.iframe so newer Streamlit versions keep working.
    text = (ROOT / "app.py").read_text(encoding="utf-8")
    assert "st.iframe(" in text and 'hasattr(st, "iframe")' in text
