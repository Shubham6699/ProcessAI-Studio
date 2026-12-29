"""The MCP server for Claude Desktop: tools are listed, run on the samples, and speak clean MCP over stdio."""

import asyncio
import sys
from pathlib import Path

import pytest

import processai

pytest.importorskip("mcp")

from mcp import Client, StdioServerParameters  # noqa: E402

import mcp_server  # noqa: E402

ROOT = Path(__file__).resolve().parents[1]
SAMPLE = str(processai.SAMPLES_DIR / "equipment_return_sop.pdf")
TOOLS = {"make_flowchart", "export_bpmn", "flow_check", "explain_step", "list_samples"}


def _call(name: str, args: dict, server=None):
    async def go():
        async with Client(server or mcp_server.server) as c:
            return await c.call_tool(name, args)
    return asyncio.run(go())


def _text(result) -> str:
    return "\n".join(b.text for b in result.content if getattr(b, "type", "") == "text")


def test_tools_are_listed():
    async def go():
        async with Client(mcp_server.server) as c:
            return {t.name for t in (await c.list_tools()).tools}
    assert TOOLS <= asyncio.run(go())


def test_list_samples_gives_full_paths():
    paths = _text(_call("list_samples", {})).splitlines()
    assert SAMPLE in paths
    assert all(Path(p).is_absolute() and Path(p).is_file() for p in paths)


def test_make_flowchart_returns_steps_quotes_mermaid_and_picture():
    res = _call("make_flowchart", {"file_paths": [SAMPLE]})
    assert not res.is_error
    text = _text(res)
    assert "Flow check:" in text and "## Steps" in text and "```mermaid" in text
    assert "Receive the return request from the customer" in text
    assert any(getattr(b, "type", "") == "image" for b in res.content)


def test_export_bpmn_writes_files(tmp_path, monkeypatch):
    monkeypatch.setenv("PROCESSAI_OUTPUT_DIR", str(tmp_path))
    res = _call("export_bpmn", {"file_paths": [SAMPLE], "out_dir": str(tmp_path)})
    assert not res.is_error, _text(res)
    bpmn = list(tmp_path.glob("*.bpmn"))
    assert bpmn and b"definitions" in bpmn[0].read_bytes()
    assert list(tmp_path.glob("*.bpmn.png")) and list(tmp_path.glob("*.report.md"))


def test_flow_check_gives_verdict_and_checks():
    text = _text(_call("flow_check", {"file_paths": [SAMPLE]}))
    assert text.splitlines()[0] in ("Flow check: YES", "Flow check: NO", "Flow check: NEEDS VISUAL CHECK")
    assert "[PASS]" in text or "[FAIL]" in text


def test_explain_step_by_number_and_words():
    by_num = _text(_call("explain_step", {"file_paths": [SAMPLE], "step": "2"}))
    assert "equipment_return_sop.pdf" in by_num and "quote confirmed in the file" in by_num
    by_words = _text(_call("explain_step", {"file_paths": [SAMPLE], "step": "warranty"}))
    assert "Check whether the item is under warranty" in by_words
    missing = _text(_call("explain_step", {"file_paths": [SAMPLE], "step": "no such step xyz"}))
    assert "No step matches" in missing


@pytest.mark.parametrize("bad", [["relative.txt"], [str(processai.SAMPLES_DIR / "does_not_exist.pdf")], []])
def test_bad_paths_give_clear_errors(bad):
    res = _call("make_flowchart", {"file_paths": bad})
    assert res.is_error
    assert any(w in _text(res) for w in ("full path", "not found", "at least one"))


def test_stdio_server_speaks_clean_mcp():
    """Started the way Claude Desktop starts it: nothing but MCP messages may reach stdout."""
    params = StdioServerParameters(command=sys.executable, args=[str(ROOT / "mcp_server.py")], cwd=str(ROOT.parent))
    res = _call("make_flowchart", {"file_paths": [SAMPLE]}, server=params)
    assert not res.is_error
    assert "## Steps" in _text(res)
