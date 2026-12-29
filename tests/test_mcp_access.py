"""The MCP server only touches allowed folders and file types, and never replaces an export without being told to."""

import asyncio
import os
import sys
import types
from pathlib import Path

import pytest

import processai

pytest.importorskip("mcp")

from mcp import Client  # noqa: E402

import mcp_server  # noqa: E402

STEPS = "1. Clerk receives the form.\n2. Clerk checks the form.\n3. Clerk files the form.\n"


def _call(name: str, args: dict):
    async def go():
        async with Client(mcp_server.server) as c:
            return await c.call_tool(name, args)
    res = asyncio.run(go())
    return res.is_error, "\n".join(b.text for b in res.content if getattr(b, "type", "") == "text")


@pytest.fixture
def box(tmp_path, monkeypatch):
    """An allowed input folder, an allowed output folder, and a folder that is off limits."""
    dirs = types.SimpleNamespace(inp=tmp_path / "in", out=tmp_path / "out", other=tmp_path / "other")
    for d in vars(dirs).values():
        d.mkdir()
        (d / "steps.txt").write_text(STEPS, encoding="utf-8")
    monkeypatch.setenv("PROCESSAI_INPUT_DIRS", str(dirs.inp))
    monkeypatch.setenv("PROCESSAI_OUTPUT_DIR", str(dirs.out))
    return dirs


def _symlink(link: Path, target: Path) -> None:
    try:
        link.symlink_to(target, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("this computer does not allow symbolic links")


# --- reading ---

def test_reads_a_file_in_the_allowed_folder(box):
    err, text = _call("make_flowchart", {"file_paths": [str(box.inp / "steps.txt")]})
    assert not err and "Clerk checks the form" in text


@pytest.mark.parametrize("tool", ["make_flowchart", "export_bpmn", "flow_check", "explain_step"])
def test_every_tool_refuses_a_file_outside_the_allowed_folders(box, tool):
    args = {"file_paths": [str(box.other / "steps.txt")]} | ({"step": "1"} if tool == "explain_step" else {})
    err, text = _call(tool, args)
    assert err and "outside the allowed input folders" in text and "PROCESSAI_INPUT_DIRS" in text


def test_dot_dot_cannot_leave_the_allowed_folder(box):
    err, text = _call("flow_check", {"file_paths": [str(box.inp / ".." / "other" / "steps.txt")]})
    assert err and "outside the allowed input folders" in text


def test_folder_with_the_same_beginning_is_not_allowed(box):
    twin = box.inp.with_name("in-private")
    twin.mkdir()
    (twin / "steps.txt").write_text(STEPS, encoding="utf-8")
    err, text = _call("flow_check", {"file_paths": [str(twin / "steps.txt")]})
    assert err and "outside the allowed input folders" in text


def test_symlink_cannot_leave_the_allowed_folder(box):
    _symlink(box.inp / "link.txt", box.other / "steps.txt")
    err, text = _call("flow_check", {"file_paths": [str(box.inp / "link.txt")]})
    assert err and "outside the allowed input folders" in text


def test_refusal_does_not_reveal_whether_the_file_exists(box):
    real = _call("flow_check", {"file_paths": [str(box.other / "steps.txt")]})
    missing = _call("flow_check", {"file_paths": [str(box.other / "nothing.txt")]})
    assert real[0] and real[1].replace("steps.txt", "X") == missing[1].replace("nothing.txt", "X")


def test_path_outside_is_refused_before_the_disk_is_touched(box, monkeypatch):
    # On Windows, only looking at \\server\share\x.pdf already contacts that server.
    roots = mcp_server._input_dirs()
    monkeypatch.setattr(mcp_server, "_input_dirs", lambda: roots)

    def boom(self, *a, **k):
        raise AssertionError("touched the disk")
    monkeypatch.setattr(Path, "resolve", boom)
    with pytest.raises(mcp_server.ToolError, match="outside the allowed input folders"):
        mcp_server._read_files([str(box.other / "steps.txt")])


@pytest.mark.parametrize("name", ["id_rsa", ".env", "server.pem", "run.exe", "notes.py"])
def test_unsupported_file_types_are_refused(box, name):
    (box.inp / name).write_text(STEPS, encoding="utf-8")
    err, text = _call("flow_check", {"file_paths": [str(box.inp / name)]})
    assert err and "file type" in text


def test_link_with_a_harmless_name_does_not_hide_the_file_type(box):
    (box.inp / "server.pem").write_text("key", encoding="utf-8")
    _symlink(box.inp / "notes.txt", box.inp / "server.pem")
    err, text = _call("flow_check", {"file_paths": [str(box.inp / "notes.txt")]})
    assert err and "file type" in text


def test_cad_files_keep_the_export_to_pdf_hint(box):
    (box.inp / "part.dwg").write_bytes(b"AC1032")
    err, text = _call("flow_check", {"file_paths": [str(box.inp / "part.dwg")]})
    assert err and "PDF" in text


# --- settings ---

def test_samples_are_always_allowed(box):
    err, _ = _call("flow_check", {"file_paths": [str(processai.SAMPLES_DIR / "equipment_return_checklist.txt")]})
    assert not err


def test_several_input_folders(box, monkeypatch):
    monkeypatch.setenv("PROCESSAI_INPUT_DIRS", os.pathsep.join([str(box.inp), str(box.other)]))
    err, _ = _call("flow_check", {"file_paths": [str(box.other / "steps.txt")]})
    assert not err


def test_default_folders_are_documents_desktop_downloads(tmp_path, monkeypatch):
    monkeypatch.delenv("PROCESSAI_INPUT_DIRS", raising=False)
    monkeypatch.delenv("PROCESSAI_OUTPUT_DIR", raising=False)
    monkeypatch.setattr(mcp_server, "_windows_folders", dict)
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    dirs = mcp_server._input_dirs()
    assert dirs == [tmp_path / "Documents", tmp_path / "Desktop", tmp_path / "Downloads", processai.SAMPLES_DIR]
    assert mcp_server._output_dir() == tmp_path / "Documents" / "ProcessAI Studio"


def test_windows_folders_moved_to_onedrive_are_found(monkeypatch):
    values = {"Personal": r"%PA_TEST%/OneDrive/Dokumente", "Desktop": r"%PA_TEST%/OneDrive/Desktop"}

    class Key:
        def __enter__(self):
            return self

        def __exit__(self, *a):
            return False

    def query(key, name):
        if name not in values:
            raise FileNotFoundError(name)
        return values[name], 2
    fake = types.SimpleNamespace(HKEY_CURRENT_USER=1, OpenKey=lambda *a: Key(), QueryValueEx=query)
    monkeypatch.setitem(sys.modules, "winreg", fake)
    monkeypatch.setattr(os.path, "expandvars", lambda s: s.replace("%PA_TEST%", "/u"))
    assert mcp_server._windows_folders() == {
        "Documents": Path("/u/OneDrive/Dokumente"), "Desktop": Path("/u/OneDrive/Desktop")}


@pytest.mark.parametrize("var,tool", [("PROCESSAI_INPUT_DIRS", "flow_check"), ("PROCESSAI_OUTPUT_DIR", "export_bpmn")])
def test_a_relative_folder_in_the_settings_is_an_error(box, monkeypatch, var, tool):
    monkeypatch.setenv(var, "somewhere")
    err, text = _call(tool, {"file_paths": [str(processai.SAMPLES_DIR / "equipment_return_checklist.txt")]})
    assert err and var in text and "full path" in text


# --- saving ---

def _export(box, **args):
    return _call("export_bpmn", {"file_paths": [str(box.inp / "steps.txt")], **args})


def test_default_export_goes_to_a_folder_inside_the_output_folder(box):
    err, _ = _export(box)
    assert not err
    assert len(list(box.out.glob("*/*.bpmn"))) == 1


def test_folder_name_alone_means_inside_the_output_folder(box):
    err, _ = _export(box, out_dir="returns")
    assert not err and list((box.out / "returns").glob("*.bpmn"))


@pytest.mark.parametrize("where", ["other", "in/../other", "relative"])
def test_export_outside_the_output_folder_is_refused(box, where):
    target = "../other/new" if where == "relative" else str(box.inp.parent / where / "new")
    err, text = _export(box, out_dir=target)
    assert err and "outside the allowed output folder" in text and "PROCESSAI_OUTPUT_DIR" in text
    assert not (box.other / "new").exists()


def test_export_cannot_leave_through_a_linked_folder(box):
    _symlink(box.out / "link", box.other)
    err, text = _export(box, out_dir="link")
    assert err and "outside the allowed output folder" in text
    assert [p.name for p in box.other.iterdir()] == ["steps.txt"]


def test_existing_exports_are_not_replaced_without_overwrite(box):
    _export(box, out_dir="a")
    bpmn = next((box.out / "a").glob("*.bpmn"))
    bpmn.write_text("my edits", encoding="utf-8")
    for p in (box.out / "a").iterdir():
        if p != bpmn:
            p.unlink()
    err, text = _export(box, out_dir="a")
    assert err and "already exist" in text and bpmn.name in text and "Ask the user" in text
    assert bpmn.read_text(encoding="utf-8") == "my edits"
    assert list((box.out / "a").iterdir()) == [bpmn]  # nothing half-saved


def test_overwrite_replaces_existing_exports(box):
    _export(box, out_dir="a")
    bpmn = next((box.out / "a").glob("*.bpmn"))
    bpmn.write_text("old", encoding="utf-8")
    err, _ = _export(box, out_dir="a", overwrite=True)
    assert not err and "definitions" in bpmn.read_text(encoding="utf-8")


def test_overwrite_does_not_write_through_a_linked_file(box):
    _export(box, out_dir="a")
    bpmn = next((box.out / "a").glob("*.bpmn"))
    bpmn.unlink()
    _symlink(bpmn, box.other / "steps.txt")
    err, text = _export(box, out_dir="a", overwrite=True)
    assert err and "outside the allowed output folder" in text
    assert (box.other / "steps.txt").read_text(encoding="utf-8") == STEPS
