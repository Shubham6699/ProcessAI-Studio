"""Offline diagram reader for flowcharts, blueprints and scanned diagrams.

Works on a raster image plus positioned text (from the PDF text layer, or
OCR for images). Deterministic computer vision only:

1. Separate "ink" (lines, outlines, text) from background (dark-background
   blueprints are inverted first; faint grid lines are ignored).
2. A text label enclosed by a closed outline is a shape. Flood-filling from the
   label finds the shape's interior; its fill ratio tells rectangle vs diamond.
3. Remove shapes and labels; what remains are connectors. Each connector that
   touches two shapes is an edge; the end with more ink (the arrowhead) is the
   target. Free text near a connector becomes the edge condition.

Everything read from geometry is reported as such: elements read from images
stay "unverified" until a person checks them.
"""

from __future__ import annotations

import io
import re
from dataclasses import dataclass, field

import numpy as np
from PIL import Image

try:  # OpenCV ships with rapidocr; optional so the rest of the app works without it
    import cv2
except Exception:  # pragma: no cover
    cv2 = None


@dataclass
class TextBox:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float
    conf: float = 1.0

    @property
    def center(self) -> tuple[int, int]:
        return int((self.x0 + self.x1) / 2), int((self.y0 + self.y1) / 2)


@dataclass
class DNode:
    id: str
    label: str
    type: str
    texts: list[TextBox]
    bbox: tuple[int, int, int, int]
    description: str = ""


@dataclass
class DEdge:
    source: str
    target: str
    condition: str = ""
    label_box: TextBox | None = None


@dataclass
class DiagramResult:
    nodes: list[DNode] = field(default_factory=list)
    edges: list[DEdge] = field(default_factory=list)
    free_text: list[TextBox] = field(default_factory=list)
    notes: list[str] = field(default_factory=list)


def available() -> bool:
    return cv2 is not None


# ---- OCR ------------------------------------------------------------------------

_OCR = None


def ocr_available() -> bool:
    try:
        import rapidocr_onnxruntime  # noqa: F401
    except Exception:
        return False
    return True


def fix_spacing(text: str) -> str:
    """OCR models often drop spaces in English text; re-segment long letter runs."""
    text = re.sub(r"(?<=\d)(?=[A-Za-z]{2})", " ", text)  # "4PACKING" -> "4 PACKING"
    text = re.sub(r"([,;:])(?=\S)", r"\1 ", text)
    try:
        import wordninja
    except Exception:
        return text

    def seg(m: re.Match) -> str:
        run = m.group(0)
        if len(run) < 6:
            return run
        if run.isupper():
            return " ".join(w for w in wordninja.split(run.lower()) if w).upper()
        parts = wordninja.split(run)
        return " ".join(parts) if parts and all(len(p) > 1 or p in "aAI" for p in parts) else run

    return re.sub(r"[A-Za-z]+", seg, text)


def ocr_image(img: Image.Image) -> list[TextBox]:
    """OCR with RapidOCR (ONNX, CPU, models bundled with the pip package). Coordinates match `img`."""
    global _OCR
    from rapidocr_onnxruntime import RapidOCR

    if _OCR is None:
        _OCR = RapidOCR()
    gray = img.convert("L")
    if float(np.median(np.array(gray))) < 128:  # light text on dark background
        gray = Image.eval(gray, lambda v: 255 - v)
    res, _ = _OCR(np.array(gray.convert("RGB")))
    out = []
    for quad, text, conf in res or []:
        xs = [p[0] for p in quad]
        ys = [p[1] for p in quad]
        if text.strip() and float(conf) >= 0.5:
            out.append(TextBox(fix_spacing(text.strip()), min(xs), min(ys), max(xs), max(ys), float(conf)))
    return out


def pdf_page_textboxes(page, scale: float) -> list[TextBox]:
    """Positioned text runs from a PDF page, in pixel coordinates of a render at `scale`."""
    tp = page.get_textpage()
    height = page.get_height()
    out = []
    for i in range(tp.count_rects()):
        left, bottom, right, top = tp.get_rect(i)
        text = tp.get_text_bounded(left, bottom, right, top).strip()
        if text:
            out.append(TextBox(" ".join(text.split()), left * scale, (height - top) * scale, right * scale, (height - bottom) * scale))
    return out


# ---- geometry ---------------------------------------------------------------------

def _ink_mask(rgb: np.ndarray) -> np.ndarray:
    gray = (0.299 * rgb[..., 0] + 0.587 * rgb[..., 1] + 0.114 * rgb[..., 2]).astype(np.float32)
    bg = float(np.median(gray))
    if bg < 128:  # light lines on dark background (blueprint)
        gray, bg = 255 - gray, 255 - bg
    thresh = bg - max(60.0, 0.4 * bg)
    return gray < thresh


def _clean_label(text: str) -> str:
    text = " ".join(text.split())
    text = re.sub(r"^\(?\d{1,3}[.)]?\s+", "", text)  # leading station / step numbers
    if text.isupper() and len(text) > 3:  # "CMM MEASUREMENT" -> "CMM Measurement"
        words = [w if len(w) <= 3 else w.capitalize() for w in text.split()]
        text = " ".join(words)
    return text


def _classify(label: str, fill_ratio: float) -> str:
    low = label.lower().strip(" .")
    if low in {"start", "begin", "start process"} or low.startswith("start"):
        return "start"
    if low in {"end", "stop", "finish", "done", "end process"}:
        return "end"
    if label.rstrip().endswith("?") or fill_ratio < 0.62:
        return "decision"
    return "task"


def analyze(image: Image.Image, texts: list[TextBox]) -> DiagramResult:
    if cv2 is None:
        return DiagramResult(notes=["OpenCV is not installed; diagram geometry was not analysed."])
    rgb = np.array(image.convert("RGB"))
    h, w = rgb.shape[:2]
    ink = _ink_mask(rgb)
    pad = 2
    text_mask = np.zeros((h, w), dtype=bool)
    for t in texts:
        text_mask[max(0, int(t.y0) - pad): int(t.y1) + pad, max(0, int(t.x0) - pad): int(t.x1) + pad] = True
    walls = (ink & ~text_mask).astype(np.uint8)

    # 1) shapes: flood fill the interior around each label
    region_of: dict[int, int] = {}  # text index -> region index
    regions: list[dict] = []
    filled = np.zeros((h + 2, w + 2), dtype=np.uint8)
    for i, t in enumerate(texts):
        cx, cy = t.center
        if not (0 <= cx < w and 0 <= cy < h):
            continue
        hit = next((k for k, r in enumerate(regions) if r["mask"][cy, cx]), None)
        if hit is not None:
            region_of[i] = hit
            continue
        canvas = walls.copy()
        mask = np.zeros((h + 2, w + 2), dtype=np.uint8)
        if canvas[cy, cx]:
            continue
        area, _, _, rect = cv2.floodFill(canvas, mask, (cx, cy), 2, flags=4 | (255 << 8))
        x, y, rw, rh = rect
        touches_border = x <= 1 or y <= 1 or x + rw >= w - 1 or y + rh >= h - 1
        if touches_border or area > 0.2 * w * h or rw < (t.x1 - t.x0) or rh < (t.y1 - t.y0):
            continue  # not enclosed: a free label (title, edge condition, annotation)
        region_mask = mask[1:-1, 1:-1].astype(bool)
        regions.append({"mask": region_mask, "bbox": (x, y, x + rw, y + rh), "area": area})
        region_of[i] = len(regions) - 1
        filled[1:-1, 1:-1] |= region_mask

    res = DiagramResult()
    for k, r in enumerate(regions):
        members = sorted((texts[i] for i, rk in region_of.items() if rk == k), key=lambda t: (t.y0, t.x0))
        if not members:
            continue
        x0, y0, x1, y1 = r["bbox"]
        fill_ratio = r["area"] / max(1, (x1 - x0) * (y1 - y0))
        title = _clean_label(members[0].text)
        desc = " ".join(_clean_label(m.text) for m in members[1:])
        label = title
        if len(members) > 1 and len(title.split()) <= 3 and desc:
            label = f"{title}: {desc}" if len(desc) < 60 else title
        res.nodes.append(DNode(id=f"d{k + 1}", label=label, type=_classify(title, fill_ratio), texts=members,
                               bbox=(x0, y0, x1, y1), description=desc))
    res.free_text = [t for i, t in enumerate(texts) if i not in region_of]
    if len(res.nodes) < 2:
        res.notes.append("Fewer than two enclosed shapes with text were found.")
        return res

    # 2) connectors: ink outside shapes (and their outlines) and outside free labels
    k_shape = max(3, round(min(h, w) / 300))
    shape_zone = np.zeros((h, w), dtype=np.uint8)
    node_zone = np.zeros((h, w), dtype=np.int32)  # touch zones, value = node index + 1
    big = cv2.getStructuringElement(cv2.MORPH_RECT, (2 * k_shape + 1, 2 * k_shape + 1))
    touch = cv2.getStructuringElement(cv2.MORPH_RECT, (3 * k_shape + 1, 3 * k_shape + 1))
    node_masks = []
    for n in res.nodes:
        k = int(n.id[1:]) - 1
        m = regions[k]["mask"].astype(np.uint8)
        outline = cv2.dilate(m, big, iterations=2)
        shape_zone |= outline
        zone = (cv2.dilate(outline, touch) > 0) & (outline == 0)
        node_zone[zone & (node_zone == 0)] = len(node_masks) + 1
        node_masks.append(outline)
    free_mask = np.zeros((h, w), dtype=bool)
    for t in res.free_text:
        free_mask[max(0, int(t.y0) - pad): int(t.y1) + pad, max(0, int(t.x0) - pad): int(t.x1) + pad] = True
    # free labels are NOT masked: they often sit on top of the connector they describe
    inner_text = text_mask & ~free_mask
    conn = (ink & ~shape_zone.astype(bool) & ~inner_text).astype(np.uint8)
    n_lab, lab, stats, _ = cv2.connectedComponentsWithStats(conn, connectivity=8)
    min_px = max(15, k_shape * 6)
    comp_nodes: dict[int, list[tuple[int, int]]] = {}
    for c in range(1, n_lab):
        if stats[c, cv2.CC_STAT_AREA] < min_px:
            continue
        zvals = node_zone[lab == c]
        zvals = zvals[zvals > 0]
        if zvals.size == 0:
            continue
        ids, counts = np.unique(zvals, return_counts=True)
        comp_nodes[c] = [(int(i) - 1, int(n)) for i, n in zip(ids, counts) if n >= 3]

    # split each connector into tails (line starts) and heads (arrowheads carry more ink)
    branches: list[tuple[int, int, int]] = []  # (component, tail node, head node)
    for c, touched in comp_nodes.items():
        if len(touched) < 2:
            continue
        touched.sort(key=lambda x: -x[1])
        top = touched[0][1]
        if len(touched) > 2:  # drop shapes the line only grazes
            touched = [(i, n) for i, n in touched if n >= 0.2 * top]
        heads = [i for i, n in touched if n >= 0.75 * top]
        tails = [i for i, n in touched if n < 0.75 * top]
        if not tails:
            if len(touched) == 2 and touched[0][1] >= 1.15 * touched[1][1]:
                heads, tails = [touched[0][0]], [touched[1][0]]
            else:  # no clear arrowhead: assume reading order (top-left first)
                ordered = sorted(heads, key=lambda i: (res.nodes[i].bbox[1], res.nodes[i].bbox[0]))
                tails, heads = ordered[:1], ordered[1:]
        for t_ in tails:
            for h_ in heads:
                if t_ != h_:
                    branches.append((c, t_, h_))

    # edge labels: each free text goes to the nearest branch of a nearby connector
    reach = 6 * k_shape + 12
    label_for: dict[tuple[int, int, int], TextBox] = {}
    used_text = set()
    for ti, t in enumerate(res.free_text):
        if len(t.text) > 40:
            continue
        ys, ye = max(0, int(t.y0) - reach), min(h, int(t.y1) + reach)
        xs, xe = max(0, int(t.x0) - reach), min(w, int(t.x1) + reach)
        window = lab[ys:ye, xs:xe]
        near = {int(c) for c in np.unique(window[window > 0])}
        cands = [b for b in branches if b[0] in near and b not in label_for]
        if not cands:
            continue
        cx, cy = t.center

        def dist(b, cx=cx, cy=cy):
            x0, y0, x1, y1 = res.nodes[b[2]].bbox
            return ((min(max(cx, x0), x1) - cx) ** 2 + (min(max(cy, y0), y1) - cy) ** 2) ** 0.5

        best = min(cands, key=dist)
        label_for[best] = t
        used_text.add(ti)

    seen = set()
    for b in branches:
        s_id, d_id = res.nodes[b[1]].id, res.nodes[b[2]].id
        if (s_id, d_id) in seen:
            continue
        seen.add((s_id, d_id))
        lb = label_for.get(b)
        res.edges.append(DEdge(source=s_id, target=d_id, condition=lb.text if lb else "", label_box=lb))
    res.free_text = [t for i, t in enumerate(res.free_text) if i not in used_text]
    return res


def _prepared(data: bytes) -> Image.Image:
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    if max(img.size) < 2200:  # small images: upscale so OCR keeps word gaps and thin lines survive
        img = img.resize((img.width * 2, img.height * 2), Image.LANCZOS)
    return img


_OCR_CACHE: dict[str, list[TextBox]] = {}


def ocr_image_bytes(data: bytes) -> list[TextBox]:
    """OCR of image bytes (same preparation as diagram analysis). Cached per image for this process run."""
    import hashlib

    key = hashlib.sha256(data).hexdigest()
    if key not in _OCR_CACHE:
        if len(_OCR_CACHE) > 32:
            _OCR_CACHE.clear()
        _OCR_CACHE[key] = ocr_image(_prepared(data)) if ocr_available() else []
    return _OCR_CACHE[key]


def text_page_from_boxes(boxes: list[TextBox], width: float) -> str | None:
    """Reading-order text if the OCR boxes look like a page of prose/steps (not a diagram), else None."""
    if not boxes:
        return None
    # Prose/step pages have long text lines; diagram labels are short ("Receive incident ticket").
    total = sum(len(b.text) for b in boxes)
    long_lines = sum(len(b.text) for b in boxes if len(b.text) >= 30 and (b.x1 - b.x0) > 0.35 * width)
    if total < 150 or long_lines < 0.6 * total:
        return None
    rows: list[list[TextBox]] = []
    for b in sorted(boxes, key=lambda t: (t.y0 + t.y1) / 2):
        mid = (b.y0 + b.y1) / 2
        if rows and abs(mid - sum((r.y0 + r.y1) / 2 for r in rows[-1]) / len(rows[-1])) < 0.5 * (b.y1 - b.y0):
            rows[-1].append(b)
        else:
            rows.append([b])
    lines = [(re.sub(r"^(\d+\s*[.)])(?=\S)", r"\1 ", " ".join(t.text for t in sorted(r, key=lambda t: t.x0))),
              min(t.y0 for t in r), max(t.y1 for t in r), min(t.x0 for t in r)) for r in rows]
    heights = sorted(y1 - y0 for _, y0, y1, _ in lines)
    h = heights[len(heights) // 2] or 1
    left = min(x for *_, x in lines)
    out, prev_bottom = [], None
    for text, y0, y1, x0 in lines:
        new_para = (prev_bottom is None or y0 - prev_bottom > 0.9 * h or re.match(r"^\s*(\d+[.)]|[-•*])\s", text)
                    or x0 - left > 3 * h and not out[-1].endswith((",", ";")))
        if new_para or not out:
            out.append(text)
        else:
            out[-1] = f"{out[-1]} {text}"
        prev_bottom = y1
    text = "\n\n".join(out)
    text = re.sub(r"([a-z)\d])([.;:!?])([A-Z])", r"\1\2 \3", text)  # OCR often drops the space after a sentence
    return re.sub(r"([a-z])\(", r"\1 (", text)


def ocr_text_page(data: bytes) -> str | None:
    """Text of a scanned page / photographed document, or None if it isn't one (or OCR is unavailable)."""
    if not ocr_available():
        return None
    boxes = ocr_image_bytes(data)
    return text_page_from_boxes(boxes, _prepared(data).width) if boxes else None


def analyze_image_bytes(data: bytes, texts: list[TextBox] | None = None) -> DiagramResult:
    img = Image.open(io.BytesIO(data))
    img.load()
    img = img.convert("RGB")
    if texts is None:
        img = _prepared(data)
        texts = ocr_image_bytes(data)
        if not texts:
            return DiagramResult(notes=["No text could be read from the image (OCR unavailable or empty)."])
    return analyze(img, texts)
