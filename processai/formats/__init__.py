"""Readers for extra document formats. Each returns (locator, text) pairs, or None for unknown types."""

from __future__ import annotations

from .markup import read_eml, read_html, read_odt, read_rtf

READERS = {".html": read_html, ".htm": read_html, ".eml": read_eml, ".rtf": read_rtf, ".odt": read_odt}
EXTRA_EXT = set(READERS)


def read_extra(ext: str, data: bytes) -> list[tuple[str, str]] | None:
    reader = READERS.get(ext)
    return reader(data) if reader else None
