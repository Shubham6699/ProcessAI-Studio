"""Old binary Office formats (Word 97-2003 .doc, Excel .xls, PowerPoint .ppt), read offline.

Small built-in readers extract the text (which is all the flowchart needs). If LibreOffice happens to be
installed already, it is used instead to convert the file to the modern format for a more faithful result.
LibreOffice is never installed by ProcessAI Studio.
"""

from __future__ import annotations

import io
import os
import re
import shutil
import struct
import subprocess
import tempfile
from pathlib import Path

OLE_MAGIC = b"\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1"
LEGACY_EXT = {".doc", ".xls", ".ppt"}
MODERN = {".doc": ".docx", ".xls": ".xlsx", ".ppt": ".pptx"}
CONVERT_TIMEOUT_S = 60


REQUIRED_STREAM = {".doc": "WordDocument", ".xls": "Workbook", ".ppt": "PowerPoint Document"}


def is_valid_container(data: bytes, ext: str) -> bool:
    """True if the bytes are an intact OLE file containing the main stream of that Office format."""
    import olefile

    try:
        if not olefile.isOleFile(io.BytesIO(data)):
            return False
        with olefile.OleFileIO(io.BytesIO(data)) as ole:
            want = REQUIRED_STREAM[ext]
            return ole.exists(want) or (ext == ".xls" and ole.exists("Book"))
    except Exception:
        return False


# ---- LibreOffice (optional, only if already installed) -----------------------------------------------------

def find_soffice() -> str | None:
    found = shutil.which("soffice") or shutil.which("libreoffice")
    if found:
        return found
    for base in (os.environ.get("ProgramFiles", r"C:\Program Files"), os.environ.get("ProgramFiles(x86)", r"C:\Program Files (x86)"),
                 "/Applications/LibreOffice.app/Contents/MacOS"):
        for name in ("LibreOffice/program/soffice.exe", "soffice"):
            p = Path(base) / name
            if p.is_file():
                return str(p)
    return None


def libreoffice_convert(data: bytes, ext: str) -> bytes | None:
    """Convert old Office bytes to the modern format with an installed LibreOffice. None if that fails."""
    soffice = find_soffice()
    if not soffice:
        return None
    with tempfile.TemporaryDirectory(prefix="processai-") as tmp:
        src = Path(tmp) / f"in{ext}"
        src.write_bytes(data)
        profile = Path(tmp, "profile").as_uri()
        try:
            subprocess.run([soffice, f"-env:UserInstallation={profile}", "--headless", "--convert-to",
                            MODERN[ext].lstrip("."), "--outdir", tmp, str(src)],
                           capture_output=True, timeout=CONVERT_TIMEOUT_S, check=False)
        except (OSError, subprocess.TimeoutExpired):
            return None
        out = Path(tmp) / f"in{MODERN[ext]}"
        return out.read_bytes() if out.is_file() else None


# ---- Excel 97-2003 ------------------------------------------------------------------------------------------

def _cell(v) -> str:
    if isinstance(v, float) and v.is_integer():
        return str(int(v))
    return str(v).strip()


def read_xls(data: bytes) -> list[tuple[str, list[str]]]:
    import xlrd

    book = xlrd.open_workbook(file_contents=data, on_demand=True)
    out = []
    for sheet in book.sheets():
        rows = []
        for r in range(sheet.nrows):
            cells = [_cell(v) for v in sheet.row_values(r)]
            while cells and not cells[-1]:
                cells.pop()
            if cells:
                rows.append(" | ".join(cells))
        out.append((sheet.name, rows))
    return out


# ---- Word 97-2003 -------------------------------------------------------------------------------------------

def _clean_word_text(raw: str) -> str:
    # Fields: \x13 instructions \x14 result \x15 -> keep the result only.
    raw = re.sub(r"\x13[^\x13\x14\x15]*\x14", "", raw)
    raw = re.sub(r"\x13[^\x13\x14\x15]*\x15", "", raw)
    raw = raw.replace("\x15", "").replace("\r", "\n").replace("\x0b", "\n").replace("\x07", "\t").replace("\x0c", "\n")
    raw = re.sub(r"[\x00-\x08\x0e-\x1f]", "", raw)
    return re.sub(r"\n{3,}", "\n\n", raw).strip()


def read_doc(data: bytes) -> str:
    """Text of a Word 97-2003 document via its piece table (FIB -> CLX -> PlcPcd)."""
    import olefile

    with olefile.OleFileIO(io.BytesIO(data)) as ole:
        wd = ole.openstream("WordDocument").read()
        flags = struct.unpack_from("<H", wd, 0x0A)[0]
        if flags & 0x0100:
            raise ValueError("encrypted Word document")
        table_name = "1Table" if flags & 0x0200 else "0Table"
        table = ole.openstream(table_name).read()
    fc_clx, lcb_clx = struct.unpack_from("<II", wd, 0x01A2)
    clx = table[fc_clx: fc_clx + lcb_clx]
    i = 0
    while i < len(clx) and clx[i] == 0x01:  # skip Prc (property modifiers)
        i += 3 + struct.unpack_from("<H", clx, i + 1)[0]
    if i >= len(clx) or clx[i] != 0x02:
        raise ValueError("no piece table")
    lcb = struct.unpack_from("<I", clx, i + 1)[0]
    plc = clx[i + 5: i + 5 + lcb]
    n = (lcb - 4) // 12
    cps = struct.unpack_from(f"<{n + 1}I", plc, 0)
    parts = []
    for k in range(n):
        fc = struct.unpack_from("<I", plc, 4 * (n + 1) + 8 * k + 2)[0]
        count = cps[k + 1] - cps[k]
        if fc & 0x40000000:  # compressed: 8-bit cp1252
            start = (fc & ~0x40000000) // 2
            parts.append(wd[start: start + count].decode("cp1252", errors="replace"))
        else:
            parts.append(wd[fc: fc + 2 * count].decode("utf-16-le", errors="replace"))
    return _clean_word_text("".join(parts))


# ---- PowerPoint 97-2003 -------------------------------------------------------------------------------------

SLIDE_LIST_WITH_TEXT, SLIDE_PERSIST_ATOM, SLIDE = 0x0FF0, 0x03F3, 0x03EE
TEXT_CHARS, TEXT_BYTES = 0x0FA0, 0x0FA8
SKIP_CONTAINERS = {0x03F8, 0x03F0, 0x0FC9}  # main master, notes, handout


def _records(buf: bytes, start: int, end: int):
    i = start
    while i + 8 <= end:
        ver_inst, rtype, rlen = struct.unpack_from("<HHI", buf, i)
        body = i + 8
        if body + rlen > end:
            break
        yield ver_inst & 0x000F, ver_inst >> 4, rtype, body, body + rlen
        i = body + rlen


def _text_of(buf: bytes, rtype: int, a: int, b: int) -> str:
    raw = buf[a:b].decode("utf-16-le" if rtype == TEXT_CHARS else "latin-1", errors="replace")
    return raw.replace("\r", "\n").replace("\x0b", "\n").strip()


def read_ppt(data: bytes) -> list[str]:
    """Text per slide of a PowerPoint 97-2003 file."""
    import olefile

    with olefile.OleFileIO(io.BytesIO(data)) as ole:
        buf = ole.openstream("PowerPoint Document").read()

    from_list: list[list[str]] = []
    from_slides: list[list[str]] = []

    def walk(start: int, end: int, in_slide: list[str] | None, in_list: bool):
        nonlocal from_list
        for ver, inst, rtype, a, b in _records(buf, start, end):
            if ver == 0xF:
                if rtype in SKIP_CONTAINERS:
                    continue
                if rtype == SLIDE_LIST_WITH_TEXT:
                    if inst == 0:  # 0 = slides (1 = masters, 2 = notes)
                        walk(a, b, None, True)
                    continue
                if rtype == SLIDE and not in_list:
                    from_slides.append([])
                    walk(a, b, from_slides[-1], False)
                    continue
                walk(a, b, in_slide, in_list)
            elif in_list and rtype == SLIDE_PERSIST_ATOM:
                from_list.append([])
            elif rtype in (TEXT_CHARS, TEXT_BYTES):
                text = _text_of(buf, rtype, a, b)
                if not text:
                    continue
                if in_list and from_list:
                    from_list[-1].append(text)
                elif in_slide is not None:
                    in_slide.append(text)

    walk(0, len(buf), None, False)
    slides = from_list if any(from_list) else from_slides
    return ["\n".join(s) for s in slides if s]
