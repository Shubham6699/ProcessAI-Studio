"""Remove characters that are invisible in documents but break XML (SVG, BPMN) or split words.

PDF readers report a hyphen at a line break as U+FFFE; Word files carry soft hyphens (U+00AD). Both mean
"one word, broken across lines", so the word is joined again. Control codes and other non-characters are
dropped because XML forbids them (a browser refuses an SVG that contains one)."""

from __future__ import annotations

import re

_HYPHEN_BREAK = re.compile("[\ufffe\u00ad][ \t]*(?:\r?\n)?[ \t]*")
_NOT_XML = re.compile("[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\ufeff\ufffe\uffff\ud800-\udfff]")
# private-use symbols (bullets and icons from symbol fonts) and zero-width marks show as empty squares or nothing
_INVISIBLE = re.compile("[\ue000-\uf8ff\u200b-\u200d\u2060]")


def clean_text(text: str) -> str:
    """Join words broken by line-end hyphenation marks and drop characters XML cannot hold."""
    return _INVISIBLE.sub("", _NOT_XML.sub("", _HYPHEN_BREAK.sub("", text)))


def xml_safe(text: str) -> str:
    """Drop characters XML 1.0 cannot hold (keeps tab, newline and carriage return)."""
    return _NOT_XML.sub("", text)


def clean_graph(g):
    """Copy of a ProcessGraph with every text field made XML-safe (exports call this first)."""
    def walk(v):
        if isinstance(v, str):
            return xml_safe(v)
        if isinstance(v, list):
            return [walk(x) for x in v]
        if isinstance(v, dict):
            return {k: walk(x) for k, x in v.items()}
        return v
    return type(g).model_validate(walk(g.model_dump(mode="json")))
