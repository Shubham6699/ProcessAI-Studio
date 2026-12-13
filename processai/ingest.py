"""Safe, lightweight file ingestion.

Turns uploaded bytes into `Source` records and citeable `SourceBlock`s.
Deterministic only: no model calls here. Unreadable or skipped content is
reported as a warning instead of being silently dropped.
"""

from __future__ import annotations

import csv
import hashlib
import io
import re
from dataclasses import dataclass, field
from pathlib import PurePath

from .formats import EXTRA_EXT, legacy, read_extra
from .schema import Source, SourceBlock
from .textclean import clean_text


@dataclass(frozen=True)
class Limits:
    file_mb: int
    total_mb: int
    files: int


LIMITS = Limits(file_mb=25, total_mb=200, files=20)
MAX_FILES = LIMITS.files
MAX_PDF_PAGES = 60
MAX_IMAGES = 12
MAX_IMAGE_PIXELS = 40_000_000
MAX_RENDER_PIXELS = 25_000_000  # cap for rendering a PDF page to a picture
# Office/OpenDocument files are zip archives: refuse "zip bombs" before parsing.
MAX_ZIP_UNPACKED = 150 * 1024 * 1024
MAX_ZIP_MEMBERS = 5000
MAX_ZIP_RATIO = 200
ZIP_EXT = {".docx", ".xlsx", ".pptx", ".odt"}
MIN_PAGE_TEXT_CHARS = 80  # below this a PDF page is treated as scanned/visual
MIN_DRAWING_PATHS = 25
DRAWING_SCALE = 2.0  # vector drawings (diagrams, blueprints) also get a page image
BLOCK_TARGET_CHARS = 1500

TEXT_EXT = {".txt", ".md", ".markdown", ".json", ".xml", ".bpmn", ".log", ".yaml", ".yml"}
TABLE_EXT = {".csv", ".tsv"}
IMAGE_EXT = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg", ".webp": "image/webp"}
CONVERT_IMAGE_EXT = {".bmp", ".gif", ".tif", ".tiff"}  # converted to PNG on upload
SUPPORTED_EXT = (TEXT_EXT | TABLE_EXT | set(IMAGE_EXT) | CONVERT_IMAGE_EXT | EXTRA_EXT
                 | legacy.LEGACY_EXT | {".pdf", ".docx", ".xlsx", ".pptx"})
# Never read these as text, even if their first bytes happen to look printable.
BINARY_EXT = {".exe", ".dll", ".msi", ".bat", ".cmd", ".ps1", ".sh", ".com", ".scr", ".bin", ".iso", ".dmg", ".zip",
              ".7z", ".rar", ".gz", ".tar", ".jar", ".apk", ".mp3", ".mp4", ".wav", ".avi", ".mov", ".mkv", ".sqlite",
              ".db", ".vsdx", ".vsd", ".pages", ".numbers", ".key"}
OCR_MARKER = "(recognized text, please check)"
UNSUPPORTED_MSG = "Couldn't read {name}: this file type isn't supported. Try saving it as PDF."
# Native CAD and 3D model files: drawings must be exported first (DXF is text inside, but not process text).
CAD_EXT = {".dwg", ".dxf", ".dwf", ".step", ".stp", ".igs", ".iges", ".stl", ".jt", ".3dxml", ".catpart", ".catproduct",
           ".catdrawing", ".sldprt", ".sldasm", ".slddrw", ".prt", ".asm", ".drw", ".x_t", ".x_b", ".sat", ".ipt", ".iam",
           ".idw", ".par", ".psm", ".ifc", ".3dm", ".skp", ".fcstd"}
CAD_MSG = ("Couldn't read {name}: CAD and 3D model files aren't supported. In your CAD program, use Export to PDF "
           "(or save the drawing as PNG) and upload that file.")

_MAGIC = {
    ".pdf": [b"%PDF"],
    ".doc": [legacy.OLE_MAGIC],
    ".xls": [legacy.OLE_MAGIC],
    ".ppt": [legacy.OLE_MAGIC],
    ".docx": [b"PK\x03\x04"],
    ".xlsx": [b"PK\x03\x04"],
    ".pptx": [b"PK\x03\x04"],
    ".png": [b"\x89PNG"],
    ".jpg": [b"\xff\xd8\xff"],
    ".jpeg": [b"\xff\xd8\xff"],
    ".webp": [b"RIFF"],
}


class IngestError(ValueError):
    """A recoverable, user-facing ingestion error."""


@dataclass
class IngestResult:
    sources: list[Source] = field(default_factory=list)
    blocks: list[SourceBlock] = field(default_factory=list)
    images: dict[str, bytes] = field(default_factory=dict)  # block_id -> bytes
    warnings: list[str] = field(default_factory=list)

    def block_map(self) -> dict[str, SourceBlock]:
        return {b.id: b for b in self.blocks}


def safe_filename(name: str) -> str:
    base = PurePath(name.replace("\\", "/")).name
    base = re.sub(r"[^A-Za-z0-9._ -]", "_", base).strip(" .")
    return base[:120] or "upload"


def _check_signature(ext: str, data: bytes) -> None:
    sigs = _MAGIC.get(ext)
    if sigs and not any(data.startswith(s) for s in sigs):
        raise IngestError(f"file content does not match its {ext} extension")


def check_zip_container(data: bytes) -> None:
    """Raise IngestError if an Office zip would unpack to something huge (zip bomb) or has too many parts."""
    import zipfile

    try:
        infos = zipfile.ZipFile(io.BytesIO(data)).infolist()
    except zipfile.BadZipFile as exc:
        raise IngestError("the file may be damaged (it is not a valid Office file)") from exc
    if len(infos) > MAX_ZIP_MEMBERS:
        raise IngestError("the file has too many parts to be a normal document")
    total = sum(i.file_size for i in infos)
    big_ratio = any(i.file_size > 1024 * 1024 and i.file_size > MAX_ZIP_RATIO * max(1, i.compress_size) for i in infos)
    if total > MAX_ZIP_UNPACKED or big_ratio:
        raise IngestError("the file is too large when unpacked (possible zip bomb)")


def _render_scale(width_pt: float, height_pt: float, scale: float) -> float:
    """Rendering scale, reduced so a huge page never becomes a huge bitmap."""
    limit = (MAX_RENDER_PIXELS / max(1.0, width_pt * height_pt)) ** 0.5
    return min(scale, limit)


_ITEM_START = re.compile(r"^\s*(?:(?:step\s*)?\d{1,3}\s*[.):\-]\s|[-*•▪]\s)", re.IGNORECASE)


def _split_long(para: str, target: int) -> list[str]:
    """Cut a paragraph longer than `target` (text with single line breaks only) at line ends, preferring the start of
    a numbered or bulleted item, then a sentence end, so a step is not split across two blocks."""
    if len(para) <= target:
        return [para]
    lines: list[str] = []
    for line in para.split("\n"):
        while len(line) > 2 * target:  # one enormous line
            lines.append(line[:target])
            line = line[target:]
        lines.append(line)
    out, cur = [], []
    for line in lines:
        if cur and sum(len(x) + 1 for x in cur) + len(line) > target:
            cut = next((i for i in range(len(cur) - 1, 0, -1) if _ITEM_START.match(cur[i])), None)
            if cut is None and _ITEM_START.match(line):
                cut = len(cur)
            if cut is None:
                cut = next((i for i in range(len(cur), 0, -1) if cur[i - 1].rstrip().endswith((".", "!", "?", ":"))), None)
            if cut is None and sum(len(x) + 1 for x in cur) > 2 * target:
                cut = len(cur)
            if cut is not None:
                out.append("\n".join(cur[:cut]))
                cur = cur[cut:]
        cur.append(line)
    if cur:
        out.append("\n".join(cur))
    return out


def _split_text(text: str, target: int = BLOCK_TARGET_CHARS) -> list[str]:
    """Split on paragraph boundaries into blocks of roughly `target` characters."""
    paras = [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()]
    if not paras:
        return []
    paras = [piece for p in paras for piece in _split_long(p, target)]
    out, cur = [], ""
    for p in paras:
        if cur and len(cur) + len(p) + 2 > target:
            out.append(cur)
            cur = p
        else:
            cur = f"{cur}\n\n{p}" if cur else p
    if cur:
        out.append(cur)
    return out


def _looks_like_text(data: bytes) -> bool:
    """True if the bytes are plausibly human-readable text (no NULs, mostly printable)."""
    head = data[:8192]
    if not head:
        return False
    if head.startswith((b"\xff\xfe", b"\xfe\xff")):  # UTF-16 BOM
        return True
    if b"\x00" in head:
        return False
    try:
        sample = head.decode("utf-8")
    except UnicodeDecodeError as exc:
        if exc.start < len(head) - 4:  # not just a character cut at the sample edge
            sample = head.decode("cp1252", errors="replace")
        else:
            sample = head[: exc.start].decode("utf-8")
    printable = sum(ch.isprintable() or ch in "\r\n\t" for ch in sample)
    return printable / max(1, len(sample)) > 0.95


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "utf-16", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


class _Builder:
    def __init__(self, res: IngestResult, source: Source):
        self.res, self.source = res, source

    def add_text(self, locator: str, text: str, kind: str = "text") -> None:
        text = clean_text(text).strip()
        if not text:
            return
        bid = f"{self.source.id}-b{len(self.source.block_ids) + 1}"
        self.res.blocks.append(
            SourceBlock(id=bid, source_id=self.source.id, locator=locator, kind=kind, text=text, char_count=len(text))
        )
        self.source.block_ids.append(bid)

    def add_image(self, locator: str, data: bytes, mime: str, note: str = "", layout: list[dict] | None = None) -> None:
        if len(self.res.images) >= MAX_IMAGES:
            self.warn(f"{locator}: image skipped (budget of {MAX_IMAGES} images reached)")
            return
        bid = f"{self.source.id}-b{len(self.source.block_ids) + 1}"
        self.res.blocks.append(
            SourceBlock(id=bid, source_id=self.source.id, locator=locator, kind="image", text=note, image_mime=mime, layout=layout or [])
        )
        self.res.images[bid] = data
        self.source.block_ids.append(bid)

    def warn(self, msg: str) -> None:
        full = f"{self.source.filename}: {msg}"
        self.source.warnings.append(full)
        self.res.warnings.append(full)


# ---- adapters --------------------------------------------------------------

def _ingest_pdf(b: _Builder, data: bytes) -> None:
    import pypdfium2 as pdfium

    try:
        pdf = pdfium.PdfDocument(data)
    except Exception as exc:  # corrupt or encrypted
        raise IngestError(f"cannot open PDF ({exc.__class__.__name__}); it may be encrypted or corrupt") from exc
    n = len(pdf)
    if n > MAX_PDF_PAGES:
        b.warn(f"only the first {MAX_PDF_PAGES} of {n} pages were read")
    for i in range(min(n, MAX_PDF_PAGES)):
        page = pdf[i]
        text = page.get_textpage().get_text_range() or ""
        text = clean_text(text.replace("\r\n", "\n").replace("\r", "\n"))
        if len(text.strip()) >= MIN_PAGE_TEXT_CHARS:
            chunks = _split_text(text)
            for j, chunk in enumerate(chunks):
                loc = f"page {i + 1}" + (f" part {j + 1}" if len(chunks) > 1 else "")
                b.add_text(loc, chunk)
            if _count_paths(page) >= MIN_DRAWING_PATHS:
                # diagram/blueprint page: text alone loses arrows and layout, keep the picture too
                from .diagram import pdf_page_textboxes

                ds = _render_scale(*page.get_size(), DRAWING_SCALE)  # layout and picture must use the same scale
                layout = [vars(t) for t in pdf_page_textboxes(page, ds)]
                b.add_image(f"page {i + 1} (drawing)", _page_png(page, ds), "image/png", layout=layout)
                b.warn(f"page {i + 1} contains a vector drawing; kept as an image too so arrows and layout can be read")
        else:
            # scanned or diagram page: keep a rendered image for vision models
            png = _page_png(page)
            b.add_image(f"page {i + 1} (rendered image)", png, "image/png", note=text.strip())
            if not _add_ocr_text(b, png, f"scanned page {i + 1}"):
                b.warn(f"page {i + 1} has little or no text layer; kept as image (needs a vision model or OCR)")
    pdf.close()


def _page_png(page, scale: float = 1.5) -> bytes:
    buf = io.BytesIO()
    w, h = page.get_size()
    page.render(scale=_render_scale(w, h, scale)).to_pil().convert("RGB").save(buf, format="PNG", optimize=True)
    return buf.getvalue()


def _count_paths(page) -> int:
    import pypdfium2.raw as pdfium_c

    try:
        return sum(1 for o in page.get_objects() if o.type == pdfium_c.FPDF_PAGEOBJ_PATH)
    except Exception:
        return 0


def _ingest_docx(b: _Builder, data: bytes) -> None:
    import docx

    doc = docx.Document(io.BytesIO(data))
    paras = []
    for p in doc.paragraphs:
        t = p.text.strip()
        if not t:
            continue
        style = (p.style.name or "").lower() if p.style is not None else ""
        if style.startswith("list number"):
            t = f"- {t}"
        paras.append(t)
    for j, chunk in enumerate(_split_text("\n\n".join(paras))):
        b.add_text(f"paragraphs part {j + 1}", chunk)
    for ti, table in enumerate(doc.tables, start=1):
        rows = [" | ".join(c.text.strip() for c in r.cells) for r in table.rows]
        b.add_text(f"table {ti}", "\n".join(rows), kind="table")
    if doc.inline_shapes:
        b.warn(f"{len(doc.inline_shapes)} embedded image(s) not analysed (DOCX images are not extracted yet)")


def _ingest_xlsx(b: _Builder, data: bytes) -> None:
    import openpyxl

    wb = openpyxl.load_workbook(io.BytesIO(data), read_only=True, data_only=True)
    for ws in wb.worksheets:
        rows = []
        for r in ws.iter_rows(values_only=True):
            cells = ["" if c is None else str(c).strip() for c in r]
            if any(cells):
                rows.append(" | ".join(cells))
            if len(rows) >= 2000:
                b.warn(f"sheet {ws.title}: truncated at 2000 rows")
                break
        _add_table_rows(b, f"sheet {ws.title}", rows)
    wb.close()


def _ingest_pptx(b: _Builder, data: bytes) -> None:
    from pptx import Presentation

    prs = Presentation(io.BytesIO(data))
    for i, slide in enumerate(prs.slides, start=1):
        parts = []
        for shape in slide.shapes:
            if getattr(shape, "has_text_frame", False) and shape.text_frame.text.strip():
                parts.append(shape.text_frame.text.strip())
            if getattr(shape, "has_table", False):
                for r in shape.table.rows:
                    parts.append(" | ".join(c.text.strip() for c in r.cells))
        b.add_text(f"slide {i}", "\n".join(parts))
        if slide.has_notes_slide and slide.notes_slide.notes_text_frame.text.strip():
            b.add_text(f"slide {i} notes", slide.notes_slide.notes_text_frame.text)


def _add_table_rows(b: _Builder, prefix: str, rows: list[str], per_block: int = 40) -> None:
    if not rows:
        return
    header = rows[0]
    for start in range(1, max(len(rows), 2), per_block):
        chunk = rows[start : start + per_block]
        body = "\n".join([header, *chunk]) if chunk else header
        b.add_text(f"{prefix} rows {start}-{start + len(chunk) - 1}" if chunk else prefix, body, kind="table")


def _ingest_table(b: _Builder, data: bytes, ext: str) -> None:
    text = _decode(data)
    delim = "\t" if ext == ".tsv" else ","
    try:
        delim = csv.Sniffer().sniff(text[:4096], delimiters=",;\t|").delimiter
    except csv.Error:
        pass
    rows = [" | ".join(c.strip() for c in r) for r in csv.reader(io.StringIO(text), delimiter=delim) if any(r)]
    _add_table_rows(b, "rows", rows)


def _ingest_image(b: _Builder, data: bytes, ext: str) -> None:
    from PIL import Image

    Image.MAX_IMAGE_PIXELS = MAX_IMAGE_PIXELS
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            w, h = im.size
    except Exception as exc:
        raise IngestError(f"unreadable image ({exc.__class__.__name__})") from exc
    if w * h > MAX_IMAGE_PIXELS:
        raise IngestError(f"image is too large ({w}x{h} pixels, max {MAX_IMAGE_PIXELS // 1_000_000} megapixels)")
    if ext in CONVERT_IMAGE_EXT:
        with Image.open(io.BytesIO(data)) as im:
            im.seek(0)  # first frame of GIF/TIFF
            out = io.BytesIO()
            im.convert("RGB").save(out, "PNG")
        data, mime = out.getvalue(), "image/png"
    else:
        mime = IMAGE_EXT[ext]
    b.add_image(f"image {w}x{h}", data, mime)
    _add_ocr_text(b, data, "scanned image")


def _ingest_legacy(b: _Builder, data: bytes, ext: str) -> None:
    """Old Office file: convert with an already-installed LibreOffice if possible, else the built-in reader."""
    if not legacy.is_valid_container(data, ext):
        raise IngestError(f"Couldn't read {b.source.filename}: the file may be damaged or password-protected.")
    if legacy.find_soffice():
        converted = legacy.libreoffice_convert(data, ext)
        if converted:
            {".doc": _ingest_docx, ".xls": _ingest_xlsx, ".ppt": _ingest_pptx}[ext](b, converted)
            return
    if ext == ".doc":
        for j, chunk in enumerate(_split_text(legacy.read_doc(data).replace("\n", "\n\n"))):
            b.add_text(f"part {j + 1}", chunk)
    elif ext == ".xls":
        for name, rows in legacy.read_xls(data):
            if len(rows) > 2000:
                b.warn(f"sheet {name}: truncated at 2000 rows")
                rows = rows[:2000]
            _add_table_rows(b, f"sheet {name}", rows)
    else:
        for i, text in enumerate(legacy.read_ppt(data), start=1):
            b.add_text(f"slide {i}", text)


def _add_ocr_text(b: _Builder, png: bytes, where: str) -> bool:
    """If the picture is a page of text (a scan or photo), add its OCR text as a citeable block."""
    from .diagram import ocr_text_page

    try:
        text = ocr_text_page(png)
    except Exception:  # OCR problems must never break ingestion
        return False
    if not text:
        return False
    chunks = _split_text(text)
    for j, chunk in enumerate(chunks):
        part = f" part {j + 1}" if len(chunks) > 1 else ""
        b.add_text(f"{where}{part} {OCR_MARKER}", chunk, kind="ocr")
    b.warn(f"{where}: text was read with OCR {OCR_MARKER}")
    return True


# ---- entry point -----------------------------------------------------------

def ingest_files(files: list[tuple[str, bytes]]) -> IngestResult:
    """Ingest a list of (filename, bytes). Raises IngestError for budget violations.

    Per-file problems (corrupt/unsupported) become warnings so other files still work.
    """
    if not files:
        raise IngestError("no files uploaded")
    lim = LIMITS
    if len(files) > lim.files:
        raise IngestError(f"too many files: {len(files)} (max {lim.files})")
    total = sum(len(d) for _, d in files)
    if total > lim.total_mb * 1024 * 1024:
        raise IngestError(f"total upload is {total / 1e6:.1f} MB (max {lim.total_mb} MB)")

    res = IngestResult()
    for idx, (raw_name, data) in enumerate(files, start=1):
        name = safe_filename(raw_name)
        ext = PurePath(name).suffix.lower()
        src = Source(
            id=f"S{idx}",
            filename=name,
            media_type=ext.lstrip(".") or "unknown",
            sha256=hashlib.sha256(data).hexdigest(),
            size_bytes=len(data),
        )
        b = _Builder(res, src)
        try:
            if len(data) > lim.file_mb * 1024 * 1024:
                raise IngestError(f"file is larger than {lim.file_mb} MB")
            known = ext in SUPPORTED_EXT
            if ext in CAD_EXT:
                b.warn(CAD_MSG.format(name=name))
                res.sources.append(src)
                continue
            if not known and (ext in BINARY_EXT or not _looks_like_text(data)):
                b.warn(UNSUPPORTED_MSG.format(name=name))
                res.sources.append(src)
                continue
            if ext in TEXT_EXT or not known:
                if not _looks_like_text(data):
                    raise IngestError("the file does not contain readable text")
            _check_signature(ext, data)
            if ext in ZIP_EXT:
                check_zip_container(data)
            if ext == ".pdf":
                _ingest_pdf(b, data)
            elif ext == ".docx":
                _ingest_docx(b, data)
            elif ext == ".xlsx":
                _ingest_xlsx(b, data)
            elif ext == ".pptx":
                _ingest_pptx(b, data)
            elif ext in TABLE_EXT:
                _ingest_table(b, data, ext)
            elif ext in IMAGE_EXT or ext in CONVERT_IMAGE_EXT:
                _ingest_image(b, data, ext)
            elif ext in legacy.LEGACY_EXT:
                _ingest_legacy(b, data, ext)
            elif ext in EXTRA_EXT:
                for loc, text in read_extra(ext, data) or []:
                    for j, chunk in enumerate(_split_text(text)):
                        b.add_text(f"{loc} part {j + 1}" if j else loc, chunk)
            else:
                for j, chunk in enumerate(_split_text(_decode(data))):
                    b.add_text(f"part {j + 1}", chunk)
            if not src.block_ids:
                b.warn("no readable content found")
        except IngestError as exc:
            b.warn(f"skipped: {exc}")
        except Exception:  # parser crash must not kill the job
            b.warn(f"skipped: Couldn't read {name}: the file may be damaged or password-protected.")
        res.sources.append(src)

    if not res.blocks:
        raise IngestError("none of the uploaded files contained readable content. " + "; ".join(res.warnings))
    return res
