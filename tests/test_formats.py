"""Any file can be uploaded: extra text formats, more image types, safe handling of unknown files."""

import io
import zipfile
from email.message import EmailMessage

import pytest

from processai.ingest import ingest_files

UNSUPPORTED = "Couldn't read {name}: this file type isn't supported. Try saving it as PDF."


def texts(res) -> str:
    return "\n".join(b.text for b in res.blocks)


def test_html_strips_tags_and_scripts():
    html = b"<html><head><script>var x='SECRET';</script><style>p{}</style></head><body><h1>Returns</h1><p>1. Check the device.</p></body></html>"
    t = texts(ingest_files([("p.html", html)]))
    assert "Check the device" in t and "Returns" in t and "SECRET" not in t and "<p>" not in t


def test_eml_subject_and_body():
    m = EmailMessage()
    m["Subject"] = "Return process"
    m["From"] = "a@example.com"
    m.set_content("1. Receive the device.\n2. Inspect it.")
    t = texts(ingest_files([("m.eml", m.as_bytes())]))
    assert "Return process" in t and "Inspect it" in t


def test_yaml_read():
    t = texts(ingest_files([("p.yaml", b"steps:\n  - Receive order\n  - Ship order\n")]))
    assert "Receive order" in t and "Ship order" in t


def test_rtf_read():
    rtf = rb"{\rtf1\ansi{\fonttbl\f0 Arial;}\f0 1. Receive the request.\par 2. Approve it.\par}"
    t = texts(ingest_files([("p.rtf", rtf)]))
    assert "Receive the request." in t and "Approve it." in t and "fonttbl" not in t


def _odt(paras: list[str]) -> bytes:
    body = "".join(f"<text:p>{p}</text:p>" for p in paras)
    xml = ('<?xml version="1.0" encoding="UTF-8"?><office:document-content '
           'xmlns:office="urn:oasis:names:tc:opendocument:xmlns:office:1.0" '
           'xmlns:text="urn:oasis:names:tc:opendocument:xmlns:text:1.0"><office:body><office:text>'
           f"{body}</office:text></office:body></office:document-content>")
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w") as z:
        z.writestr("mimetype", "application/vnd.oasis.opendocument.text")
        z.writestr("content.xml", xml)
    return buf.getvalue()


def test_odt_paragraphs():
    t = texts(ingest_files([("p.odt", _odt(["1. Log the ticket.", "2. Close the ticket."]))]))
    assert "Log the ticket." in t and "Close the ticket." in t


@pytest.mark.parametrize("ext,fmt", [(".bmp", "BMP"), (".gif", "GIF"), (".tif", "TIFF"), (".tiff", "TIFF")])
def test_more_image_types_become_png(ext, fmt):
    from PIL import Image
    buf = io.BytesIO()
    Image.new("RGB", (40, 30), "white").save(buf, fmt)
    res = ingest_files([("img" + ext, buf.getvalue())])
    img = [b for b in res.blocks if b.kind == "image"]
    assert img and img[0].image_mime == "image/png"
    assert res.images[img[0].id].startswith(b"\x89PNG")


def test_unknown_text_ext_read():
    t = texts(ingest_files([("settings.ini", b"[process]\nstep1 = Receive order\n")]))
    assert "Receive order" in t


def test_binary_unknown_skipped_with_message():
    res = ingest_files([("tool.exe", b"MZ\x90\x00\x03\x00\x00\x00" + bytes(range(256)) * 4),
                        ("ok.txt", b"1. Do the thing.")])
    assert any(UNSUPPORTED.format(name="tool.exe") in w for w in res.warnings)


def test_binary_renamed_txt_skipped():
    res = ingest_files([("fake.txt", bytes(range(256)) * 8), ("ok.txt", b"1. Do the thing.")])
    assert any(w.startswith("fake.txt") for w in res.warnings)
    assert all(b.source_id != "S1" for b in res.blocks)


def test_other_files_continue():
    res = ingest_files([("x.zip", b"PK\x03\x04" + bytes(300)), ("ok.txt", b"1. Do the thing.")])
    assert "Do the thing." in texts(res)


def test_long_text_without_blank_lines_is_split_into_blocks():
    # Many files use single line breaks only; one giant block would become one huge, slow model call.
    from processai.ingest import BLOCK_TARGET_CHARS, ingest_files
    text = "\n".join(f"{i}. The clerk checks item {i} and records the result in the log." for i in range(1, 400))
    res = ingest_files([("steps.txt", text.encode())])
    assert len(res.blocks) > 1
    assert all(b.char_count <= BLOCK_TARGET_CHARS for b in res.blocks)
    assert "".join(b.text for b in res.blocks).replace("\n", "") == text.replace("\n", "")


def test_cad_files_get_a_clear_export_hint():
    # DXF is text inside, but reading it as text would produce nonsense steps.
    from processai.ingest import ingest_files
    dxf = b"0\nSECTION\n2\nHEADER\n9\n$ACADVER\n1\nAC1015\n0\nENDSEC\n0\nEOF\n"
    res = ingest_files([("bracket.dxf", dxf), ("part.dwg", b"AC1032\x00\x00binary"), ("steps.txt", b"1. Do it.\n2. Check it.")])
    for name in ("bracket.dxf", "part.dwg"):
        assert any(f"Couldn't read {name}" in w and "Export to PDF" in w for w in res.warnings), res.warnings
    assert not any(b.source_id in ("S1", "S2") for b in res.blocks)
