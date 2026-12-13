"""Self-contained HTML page that renders BPMN 2.0 XML visually with bpmn-js (read-only, pan and zoom).

bpmn-js 17.11.1 is bundled in `static/bpmn-js/` and inlined into the page, so the viewer works with no
internet connection and the browser contacts no third-party server. The XML is embedded as a JSON
string literal, never as raw HTML.
"""
from __future__ import annotations

import json
import re
from functools import lru_cache
from pathlib import Path

BPMN_JS_VERSION = "17.11.1"
STATIC = Path(__file__).parent / "static" / "bpmn-js"


@lru_cache(maxsize=None)
def _asset(name: str) -> str:
    text = (STATIC / name).read_text(encoding="utf-8")
    tag = "script" if name.endswith(".js") else "style"  # never let the asset close its own tag early
    return re.sub(rf"</({tag})", r"<\/\1", text, flags=re.I)


def _tags() -> str:
    return (f"<style>{_asset('diagram-js.css')}</style>\n<style>{_asset('bpmn-js.css')}</style>\n"
            f"<script>{_asset('bpmn-navigated-viewer.production.min.js')}</script>")


def viewer_html(xml: str | bytes, height: int = 520) -> str:
    if isinstance(xml, bytes):
        xml = xml.decode("utf-8")
    payload = json.dumps(xml).replace("</", "<\\/")
    return f"""<!doctype html><html><head><meta charset="utf-8">
{_tags()}
<style>
 html,body{{margin:0;font-family:sans-serif}}
 #canvas{{height:{int(height) - 34}px;border:1px solid #ddd;border-radius:6px;background:#fff}}
 #bar{{display:flex;gap:6px;align-items:center;height:30px;font-size:12px;color:#555}}
 #bar button{{font-size:12px;padding:2px 8px;cursor:pointer}}
 #msg{{margin-left:auto}}
</style></head><body>
<div id="bar"><button id="fit">Fit</button><button id="zin">+</button><button id="zout">&minus;</button>
<span id="msg">Drag to move the diagram, use + / − to zoom, Fit to reset.</span></div>
<div id="canvas"></div>
<script>
(function () {{
  const msg = document.getElementById('msg');
  const el = document.getElementById('canvas');
  if (typeof BpmnJS === 'undefined') {{ msg.textContent = 'Could not load the BPMN viewer. Download the .bpmn file and open it in demo.bpmn.io.'; return; }}
  let viewer = null, busy = false;
  const visible = () => el.offsetWidth > 50 && el.offsetHeight > 50;
  const canvas = () => viewer && viewer.get('canvas');
  const fit = () => {{ if (canvas()) canvas().zoom('fit-viewport', 'auto'); }};
  const step = (f) => {{ const c = canvas(); if (!c) return; const z = c.zoom(); if (isFinite(z) && z > 0) c.zoom(Math.min(4, Math.max(0.1, z * f)), 'auto'); else fit(); }};
  document.getElementById('fit').onclick = fit;
  document.getElementById('zin').onclick = () => step(1.25);
  document.getElementById('zout').onclick = () => step(0.8);
  // Text is measured when drawn, so draw only once the frame is visible (a collapsed expander has zero size).
  async function draw() {{
    if (busy || viewer || !visible()) return;
    busy = true;
    viewer = new BpmnJS({{ container: el, zoomScroll: {{ enabled: false }} }});  // mouse wheel scrolls the page, not the diagram
    try {{
      const r = await viewer.importXML({payload});
      fit();
      document.body.dataset.rendered = String(r.warnings.length);
    }} catch (e) {{ msg.textContent = 'BPMN could not be displayed: ' + e.message; document.body.dataset.rendered = 'error'; }}
    busy = false;
  }}
  new ResizeObserver(() => {{ if (!viewer) draw(); else if (visible()) fit(); }}).observe(el);
  document.addEventListener('visibilitychange', draw);
  draw();
}})();
</script></body></html>"""
