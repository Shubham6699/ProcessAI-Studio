"""Text from HTML, e-mail, RTF and OpenDocument text. Standard library + striprtf + defusedxml only."""

from __future__ import annotations

import email
import email.policy
import io
import zipfile
from html.parser import HTMLParser

from defusedxml import ElementTree as SafeET

ODF_TEXT = "urn:oasis:names:tc:opendocument:xmlns:text:1.0"
BLOCK_TAGS = {"p", "div", "br", "li", "tr", "h1", "h2", "h3", "h4", "h5", "h6", "table", "section", "article"}


def _decode(data: bytes) -> str:
    for enc in ("utf-8-sig", "cp1252", "latin-1"):
        try:
            return data.decode(enc)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


class _TextOnly(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self._skip = 0

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "noscript", "template"):
            self._skip += 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_endtag(self, tag):
        if tag in ("script", "style", "noscript", "template") and self._skip:
            self._skip -= 1
        elif tag in BLOCK_TAGS:
            self.parts.append("\n\n")

    def handle_data(self, data):
        if not self._skip:
            self.parts.append(data)


def html_to_text(html: str) -> str:
    p = _TextOnly()
    p.feed(html)
    p.close()
    lines = [" ".join(line.split()) for line in "".join(p.parts).split("\n")]
    return "\n".join(lines).strip()


def read_html(data: bytes) -> list[tuple[str, str]]:
    return [("page", html_to_text(_decode(data)))]


def read_eml(data: bytes) -> list[tuple[str, str]]:
    msg = email.message_from_bytes(data, policy=email.policy.default)
    head = f"Subject: {msg.get('subject', '')}"
    body = msg.get_body(preferencelist=("plain", "html"))
    text = ""
    if body is not None:
        text = body.get_content()
        if body.get_content_type() == "text/html":
            text = html_to_text(text)
    return [("message", f"{head}\n\n{text}")]


def read_rtf(data: bytes) -> list[tuple[str, str]]:
    from striprtf.striprtf import rtf_to_text
    return [("document", rtf_to_text(_decode(data), errors="ignore"))]


def read_odt(data: bytes) -> list[tuple[str, str]]:
    with zipfile.ZipFile(io.BytesIO(data)) as z:
        info = z.getinfo("content.xml")
        if info.file_size > 50 * 1024 * 1024:
            raise ValueError("content.xml too large")
        root = SafeET.fromstring(z.read(info))
    paras = []
    for el in root.iter():
        if el.tag in (f"{{{ODF_TEXT}}}p", f"{{{ODF_TEXT}}}h"):
            t = "".join(el.itertext()).strip()
            if t:
                paras.append(t)
    return [("document", "\n\n".join(paras))]
