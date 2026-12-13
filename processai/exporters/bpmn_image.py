"""BPMN diagram as a picture (SVG, PNG, PDF), drawn on the server from the same layout as the BPMN XML.

Pure Python: SVG is written directly; PNG and PDF are drawn with Pillow. No browser, Graphviz or Cairo is
needed, so this works the same on Windows, Linux and Streamlit Cloud. The geometry comes from
``compute_layout``, so the picture and the .bpmn file always show the same diagram.
"""
from __future__ import annotations

import io
from html import escape

from PIL import Image, ImageDraw, ImageFont

from ..render import banner
from ..schema import NodeType, ProcessGraph
from ..textclean import clean_graph
from .bpmn import _kind, compute_layout, short_label

HEADER = 56  # space above the diagram for the title and review stamp
INK, LANE_LINE, MUTED = "#22242a", "#5b6170", "#5b6170"
TASK_FILL, POOL_FILL = "#ffffff", "#ffffff"
STAMP = {"approved": "#1b7f3b", "rejected": "#b42318", "needs_clarification": "#b54708", "draft": "#b54708"}


# ---- text measuring (shared by SVG and raster so wrapping matches) ---------------

_FONTS: dict[tuple[int, bool], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _font(size: int, bold: bool = False):
    key = (size, bold)
    if key not in _FONTS:
        f = None
        for name in (("DejaVuSans-Bold.ttf", "arialbd.ttf") if bold else ("DejaVuSans.ttf", "arial.ttf")):
            try:
                f = ImageFont.truetype(name, size)
                break
            except OSError:
                continue
        _FONTS[key] = f or ImageFont.load_default(size=size)
    return _FONTS[key]


def _width(text: str, size: int, bold: bool = False) -> float:
    return float(_font(size, bold).getlength(text))


def wrap(text: str, max_w: float, size: int, max_lines: int = 5, bold: bool = False) -> list[str]:
    words, lines, cur = text.split(), [], ""
    for w in words:
        trial = f"{cur} {w}".strip()
        if _width(trial, size, bold) <= max_w or not cur:
            cur = trial
        else:
            lines.append(cur)
            cur = w
    if cur:
        lines.append(cur)
    lines = [ln if _width(ln, size, bold) <= max_w else _clip(ln, max_w, size, bold) for ln in lines]
    if len(lines) > max_lines:
        lines = lines[:max_lines]
        lines[-1] = _clip(lines[-1] + " …", max_w, size, bold)
    return lines


def _clip(s: str, max_w: float, size: int, bold: bool) -> str:
    while s and _width(s + "…", size, bold) > max_w:
        s = s[:-1]
    return s.rstrip() + "…"


# ---- scene: a flat list of primitives both back ends can draw -----------------------

def scene(g: ProcessGraph) -> tuple[float, float, list[tuple]]:
    g = clean_graph(g)  # hidden characters from source files would make the XML invalid
    lay = compute_layout(g)
    items: list[tuple] = []
    xs, ys = [40.0], [40.0]
    if lay["pool"]:
        px, py, pw, ph = lay["pool"]
        items.append(("rect", px, py, pw, ph, 0, POOL_FILL, INK, 1.5))
        items.append(("vtext", px, py, 30, ph, g.title, 12, True))
        for ln, (lx, ly, lw, lh) in lay["bands"].items():
            items.append(("rect", lx, ly, lw, lh, 0, None, LANE_LINE, 1))
            items.append(("vtext", lx, ly, 30, lh, ln, 11, False))
        xs.append(px + pw)
        ys.append(py + ph)
    for e in g.edges:
        wps = lay["waypoints"].get(e.id)
        if wps:
            items.append(("arrow", wps))
    for n in g.nodes:
        x, y, w, h = lay["boxes"][n.id]
        k = _kind(n.type)
        if k == "task":
            items.append(("rect", x, y, w, h, 10, TASK_FILL, INK, 1.6 if n.type == NodeType.TASK else 3))
            items.append(("text", x + 6, y + 4, w - 12, h - 8, short_label(n.label), 12, False))
        elif k == "event":
            items.append(("circle", x + w / 2, y + h / 2, w / 2, 4 if n.type == NodeType.END else 1.6))
        else:
            items.append(("diamond", x, y, w, h, "+" if n.type in (NodeType.PARALLEL_SPLIT, NodeType.PARALLEL_JOIN) else "x"))
        xs.append(x + w)
        ys.append(y + h)
    for el_id, (lx, ly, lw, lh) in lay["labels"].items():
        text = next((short_label(n.label) for n in g.nodes if n.id == el_id), None)
        if text is None:
            text = next((e.condition or "" for e in g.edges if e.id == el_id), "")
        items.append(("text", lx - 4, ly, lw + 8, lh + 2, text, 10, False))
        xs.append(lx + lw)
        ys.append(ly + lh)
    for wps in lay["waypoints"].values():
        xs += [p[0] for p in wps]
        ys += [p[1] for p in wps]
    return max(xs) + 30, max(ys) + 30, items


def _fw(bold: bool) -> str:
    return ' font-weight="bold"' if bold else ""


# ---- SVG ----------------------------------------------------------------------------

def to_bpmn_svg(g: ProcessGraph) -> bytes:
    g = clean_graph(g)
    w, h, items = scene(g)
    W, H = w, h + HEADER
    out = [f'<svg xmlns="http://www.w3.org/2000/svg" width="{W:.0f}" height="{H:.0f}" viewBox="0 0 {W:.0f} {H:.0f}" '
           'font-family="DejaVu Sans, Arial, Helvetica, sans-serif">',
           '<defs><marker id="ah" viewBox="0 0 10 10" refX="10" refY="5" markerWidth="9" markerHeight="9" orient="auto">'
           f'<path d="M0,0 L10,5 L0,10 z" fill="{INK}"/></marker></defs>',
           f'<rect width="{W:.0f}" height="{H:.0f}" fill="#ffffff"/>',
           f'<text x="20" y="24" font-size="16" font-weight="bold" fill="{INK}">{escape(g.title)}</text>',
           f'<text x="20" y="44" font-size="12" fill="{STAMP.get(g.review_status.value, MUTED)}">{escape(banner(g))}</text>',
           f'<g transform="translate(0,{HEADER})">']
    for it in items:
        kind = it[0]
        if kind == "rect":
            _, x, y, rw, rh, r, fill, stroke, sw = it
            out.append(f'<rect x="{x:.1f}" y="{y:.1f}" width="{rw:.1f}" height="{rh:.1f}" rx="{r}" '
                       f'fill="{fill or "none"}" stroke="{stroke}" stroke-width="{sw}"/>')
        elif kind == "circle":
            _, cx, cy, r, sw = it
            out.append(f'<circle cx="{cx:.1f}" cy="{cy:.1f}" r="{r - sw / 2:.1f}" fill="#fff" stroke="{INK}" stroke-width="{sw}"/>')
        elif kind == "diamond":
            _, x, y, dw, dh, mark = it
            cx, cy = x + dw / 2, y + dh / 2
            out.append(f'<polygon points="{cx},{y} {x + dw},{cy} {cx},{y + dh} {x},{cy}" fill="#fff" stroke="{INK}" stroke-width="1.6"/>')
            d = dw * 0.18
            if mark == "x":
                out.append(f'<path d="M{cx - d},{cy - d} L{cx + d},{cy + d} M{cx + d},{cy - d} L{cx - d},{cy + d}" '
                           f'stroke="{INK}" stroke-width="3.5"/>')
            else:
                out.append(f'<path d="M{cx},{cy - d * 1.3} L{cx},{cy + d * 1.3} M{cx - d * 1.3},{cy} L{cx + d * 1.3},{cy}" '
                           f'stroke="{INK}" stroke-width="3.5"/>')
        elif kind == "arrow":
            pts = " ".join(f"{x:.1f},{y:.1f}" for x, y in it[1])
            out.append(f'<polyline points="{pts}" fill="none" stroke="{INK}" stroke-width="1.4" marker-end="url(#ah)"/>')
        elif kind == "text":
            _, x, y, tw, th, text, size, bold = it
            lines = wrap(text, tw, size, max_lines=max(1, int(th // (size + 3)) or 1), bold=bold)
            lh = size + 3
            y0 = y + th / 2 - lh * len(lines) / 2 + size
            for i, ln in enumerate(lines):
                out.append(f'<text x="{x + tw / 2:.1f}" y="{y0 + i * lh:.1f}" font-size="{size}" text-anchor="middle" '
                           f'fill="{INK}"{_fw(bold)}>{escape(ln)}</text>')
        elif kind == "vtext":
            _, x, y, tw, th, text, size, bold = it
            ln = wrap(text, th - 12, size, max_lines=1, bold=bold)[0]
            cx, cy = x + tw / 2, y + th / 2
            out.append(f'<text x="{cx:.1f}" y="{cy:.1f}" font-size="{size}" text-anchor="middle" dominant-baseline="central" '
                       f'transform="rotate(-90 {cx:.1f} {cy:.1f})" fill="{INK}"{_fw(bold)}>'
                       f'{escape(ln)}</text>')
    out.append("</g></svg>")
    return "\n".join(out).encode("utf-8")


# ---- PNG / PDF (Pillow) -----------------------------------------------------------------

def _raster(g: ProcessGraph, scale: float = 2.0) -> Image.Image:
    g = clean_graph(g)
    w, h, items = scene(g)
    W, H = int((w) * scale), int((h + HEADER) * scale)
    img = Image.new("RGB", (W, H), "white")
    d = ImageDraw.Draw(img)
    S = lambda v: v * scale  # noqa: E731
    P = lambda x, y: (x * scale, (y + HEADER) * scale)  # noqa: E731
    d.text((S(20), S(10)), g.title, fill=INK, font=_font(int(S(16)), True))
    d.text((S(20), S(32)), banner(g), fill=STAMP.get(g.review_status.value, MUTED), font=_font(int(S(12))))
    for it in items:
        kind = it[0]
        if kind == "rect":
            _, x, y, rw, rh, r, fill, stroke, sw = it
            box = [P(x, y), P(x + rw, y + rh)]
            d.rounded_rectangle(box, radius=S(r), fill=fill, outline=stroke, width=max(1, round(S(sw))))
        elif kind == "circle":
            _, cx, cy, r, sw = it
            (px, py) = P(cx, cy)
            d.ellipse([px - S(r), py - S(r), px + S(r), py + S(r)], fill="white", outline=INK, width=max(1, round(S(sw))))
        elif kind == "diamond":
            _, x, y, dw, dh, mark = it
            cx, cy = x + dw / 2, y + dh / 2
            d.polygon([P(cx, y), P(x + dw, cy), P(cx, y + dh), P(x, cy)], fill="white", outline=INK, width=max(1, round(S(1.6))))
            q = dw * 0.18
            lw = max(1, round(S(3.5)))
            if mark == "x":
                d.line([P(cx - q, cy - q), P(cx + q, cy + q)], fill=INK, width=lw)
                d.line([P(cx + q, cy - q), P(cx - q, cy + q)], fill=INK, width=lw)
            else:
                d.line([P(cx, cy - q * 1.3), P(cx, cy + q * 1.3)], fill=INK, width=lw)
                d.line([P(cx - q * 1.3, cy), P(cx + q * 1.3, cy)], fill=INK, width=lw)
        elif kind == "arrow":
            pts = it[1]
            (x1, y1), (x2, y2) = pts[-2], pts[-1]
            L = max(1e-6, ((x2 - x1) ** 2 + (y2 - y1) ** 2) ** 0.5)
            ux, uy = (x2 - x1) / L, (y2 - y1) / L
            tip = (x2, y2)
            base = (x2 - ux * 9, y2 - uy * 9)
            line_pts = [P(*p) for p in pts[:-1]] + [P(*base)]
            d.line(line_pts, fill=INK, width=max(1, round(S(1.4))), joint="curve")
            d.polygon([P(*tip), P(base[0] - uy * 4.5, base[1] + ux * 4.5), P(base[0] + uy * 4.5, base[1] - ux * 4.5)], fill=INK)
        elif kind == "text":
            _, x, y, tw, th, text, size, bold = it
            lines = wrap(text, tw, size, max_lines=max(1, int(th // (size + 3)) or 1), bold=bold)
            f = _font(int(S(size)), bold)
            lh = size + 3
            y0 = y + th / 2 - lh * len(lines) / 2
            for i, ln in enumerate(lines):
                px, py = P(x + tw / 2, y0 + i * lh)
                d.text((px, py), ln, fill=INK, font=f, anchor="ma")
        elif kind == "vtext":
            _, x, y, tw, th, text, size, bold = it
            ln = wrap(text, th - 12, size, max_lines=1, bold=bold)[0]
            f = _font(int(S(size)), bold)
            tmp = Image.new("RGBA", (int(S(th)), int(S(tw))), (255, 255, 255, 0))
            ImageDraw.Draw(tmp).text((S(th) / 2, S(tw) / 2), ln, fill=INK, font=f, anchor="mm")
            rot = tmp.rotate(90, expand=True)
            img.paste(rot, (int(S(x)), int(S(y + HEADER))), rot)
    return img


def to_bpmn_png(g: ProcessGraph) -> bytes:
    buf = io.BytesIO()
    _raster(g).save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def to_bpmn_pdf(g: ProcessGraph) -> bytes:
    buf = io.BytesIO()
    _raster(g, scale=2.5).save(buf, format="PDF", resolution=180.0, title=g.title, author="ProcessAI Studio")
    return buf.getvalue()
