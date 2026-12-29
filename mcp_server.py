"""ProcessAI Studio as an MCP server, so Claude Desktop (or any MCP client) can make flowcharts from your files.

Run by Claude Desktop, not by hand. Setup: README section "Use with Claude Desktop".
Quick check from a terminal:  python mcp_server.py --check

The server talks to Claude Desktop over stdin/stdout and uses the offline rules engine (the same one as the app). The
tool results, with quotes from your files, go to Claude as part of the chat.

It reads documents only from the allowed input folders and saves only into the allowed output folder. Change them with
two settings in the Claude Desktop config (see MCP.md):
  PROCESSAI_INPUT_DIRS   folders to read from, separated by ; on Windows and : elsewhere
                         (default: Documents, Desktop and Downloads; the samples always work)
  PROCESSAI_OUTPUT_DIR   folder to save into (default: Documents/ProcessAI Studio)
"""

from __future__ import annotations

import contextlib
import os
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent
if str(ROOT) not in sys.path:  # so "processai" is found when Claude Desktop starts this file from another folder
    sys.path.insert(0, str(ROOT))

from mcp.server.mcpserver import Image, MCPServer  # noqa: E402
from mcp.server.mcpserver.exceptions import ToolError  # noqa: E402

import processai  # noqa: E402
from processai.heuristic import HeuristicProvider  # noqa: E402
from processai.ingest import CAD_EXT, CAD_MSG, SUPPORTED_EXT  # noqa: E402
from processai.pipeline import Pipeline  # noqa: E402

# Same limits as the app.
MAX_FILES = 20
MAX_FILE_BYTES = 25 * 1024 * 1024
MAX_TOTAL_BYTES = 200 * 1024 * 1024

# File name suffix for each export the pipeline makes.
EXPORT_NAMES = {
    "bpmn": "bpmn",
    "bpmn_png": "bpmn.png",
    "bpmn_svg": "bpmn.svg",
    "bpmn_pdf": "bpmn.pdf",
    "report_md": "report.md",
    "json": "json",
    "pdf": "pdf",
    "svg": "svg",
    "png": "png",
}

server = MCPServer(
    "ProcessAI Studio",
    version=processai.__version__,
    instructions=(
        "Turns process documents (SOPs, policies, checklists, spreadsheets, slides, scans, diagrams) into an "
        "evidence-backed flowchart and BPMN 2.0, fully offline. Pass absolute file paths on the user's computer; only "
        "files in the allowed folders can be read. "
        "Use make_flowchart to show the process, flow_check for the trust verdict, explain_step for the source of a step, "
        "export_bpmn to save files, list_samples to try it. Set overwrite in export_bpmn only after the user said yes."
    ),
)


def _windows_folders() -> dict[str, Path]:
    """Where Windows really keeps Documents, Desktop and Downloads (OneDrive or another drive may hold them)."""
    try:
        import winreg
    except ImportError:  # not Windows
        return {}
    names = {"Documents": "Personal", "Desktop": "Desktop", "Downloads": "{374DE290-123F-4565-9164-39C4925E467B}"}
    found = {}
    with contextlib.suppress(OSError), winreg.OpenKey(
            winreg.HKEY_CURRENT_USER, r"Software\Microsoft\Windows\CurrentVersion\Explorer\User Shell Folders") as key:
        for folder, value in names.items():
            with contextlib.suppress(OSError):
                found[folder] = Path(os.path.expandvars(winreg.QueryValueEx(key, value)[0]))
    return found


def _user_folder(name: str) -> Path:
    return _windows_folders().get(name) or Path.home() / name


def _setting(var: str, value: str) -> Path:
    p = Path(value.strip()).expanduser()
    if not p.is_absolute():
        raise ToolError(f"The setting {var} needs a full path, not {value!r}. Fix it in the Claude Desktop config.")
    return p


def _input_dirs() -> list[Path]:
    """Folders the tools may read from."""
    dirs = [_setting("PROCESSAI_INPUT_DIRS", d)
            for d in os.environ.get("PROCESSAI_INPUT_DIRS", "").split(os.pathsep) if d.strip()]
    return (dirs or [_user_folder(n) for n in ("Documents", "Desktop", "Downloads")]) + [processai.SAMPLES_DIR]


def _output_dir() -> Path:
    """The one folder export_bpmn may save into."""
    value = os.environ.get("PROCESSAI_OUTPUT_DIR", "")
    return _setting("PROCESSAI_OUTPUT_DIR", value) if value.strip() else _user_folder("Documents") / "ProcessAI Studio"


def _resolve_inside(path: Path, folders: list[Path]) -> Path | None:
    """The real location of path if it is inside one of the folders, otherwise None."""
    # Compare the text first: on Windows, only looking at \\server\share already contacts that server.
    plain = Path(os.path.normpath(path))
    if not any(plain.is_relative_to(os.path.normpath(f)) for f in folders):
        return None
    real = path.resolve()  # follows links, so a link cannot lead out of the folder
    return real if any(real.is_relative_to(f.resolve()) for f in folders) else None


def _output_path(path: Path) -> Path:
    root = _output_dir()
    real = _resolve_inside(path, [root])
    if real is None:
        raise ToolError(f"Not saved: {path} is outside the allowed output folder {root}. Leave out_dir empty or give a "
                        "folder name inside it. The user can change the folder with PROCESSAI_OUTPUT_DIR (see MCP.md).")
    return real


def _read_files(file_paths: list[str]) -> list[tuple[str, bytes]]:
    """Read the files, with clear errors and the app's size limits."""
    if not file_paths:
        raise ToolError("Give at least one file path.")
    if len(file_paths) > MAX_FILES:
        raise ToolError(f"At most {MAX_FILES} files at once.")
    allowed = _input_dirs()
    files, total = [], 0
    for raw in file_paths:
        p = Path(raw).expanduser()
        if not p.is_absolute():
            raise ToolError(f"Use a full path, for example C:\\Users\\you\\Documents\\{p.name}: {raw}")
        given, p = p, _resolve_inside(p, allowed)
        if p is None:
            raise ToolError(f"Not read: {given} is outside the allowed input folders: {', '.join(map(str, allowed))}. "
                            "Move the file into one of them, or the user can allow more folders with "
                            "PROCESSAI_INPUT_DIRS (see MCP.md).")
        if p.suffix.lower() in CAD_EXT:
            raise ToolError(CAD_MSG.format(name=p.name))
        if p.suffix.lower() not in SUPPORTED_EXT:
            raise ToolError(f"Not read: {p.name} has an unsupported file type. Supported: {', '.join(sorted(SUPPORTED_EXT))}")
        if not p.is_file():
            raise ToolError(f"File not found: {given}")
        size = p.stat().st_size
        if size > MAX_FILE_BYTES:
            raise ToolError(f"{p.name} is larger than 25 MB.")
        total += size
        if total > MAX_TOTAL_BYTES:
            raise ToolError("The files are larger than 200 MB together.")
        files.append((p.name, p.read_bytes()))
    return files


def _run(file_paths: list[str], task: str, mode: str):
    if mode not in ("reconstruct", "propose"):
        raise ToolError("mode must be 'reconstruct' or 'propose'.")
    files = _read_files(file_paths)
    pipe = Pipeline(HeuristicProvider())
    # stdout carries the MCP messages: anything a library prints must go to stderr instead.
    with contextlib.redirect_stdout(sys.stderr):
        res = pipe.run(files, task=task, mode=mode)
    return pipe, res


def _summary(res) -> str:
    """The process as plain text: steps, decisions, flow check, open questions, warnings."""
    g = res.graph
    if g is None:
        errs = "; ".join(e["message"] for e in res.errors) or "no process steps were found"
        return f"No flowchart could be made: {errs}"
    labels = {n.id: n.label for n in g.nodes}
    lines = [f"# {g.title or 'Process'}", ""]
    fc = res.state.get("flow_check") or {}
    if fc:
        lines += [f"Flow check: {fc.get('verdict', '?')} - {fc.get('summary', '')}", ""]
    lines.append("## Steps")
    for i, n in enumerate(g.nodes, 1):
        kind = n.type.value if hasattr(n.type, "value") else str(n.type)
        lane = f" [{n.lane}]" if n.lane else ""
        quote = next((e.quote for e in n.evidence if e.quote), "")
        src = f'  (source: "{quote[:120]}")' if quote else ""
        lines.append(f"{i}. {n.label}{lane} ({kind}){src}")
    lines += ["", "## Arrows"]
    for e in g.edges:
        cond = f" [if {e.condition}]" if e.condition else ""
        lines.append(f"- {labels.get(e.source, e.source)} -> {labels.get(e.target, e.target)}{cond}")
    if g.open_questions:
        lines += ["", "## Open questions"] + [f"- {q.question}" for q in g.open_questions]
    if res.findings:
        lines += ["", "## Findings"] + [f"- {f['severity']}: {f['message']}" for f in res.findings]
    warnings = res.state.get("ingest_warnings") or []
    if warnings:
        lines += ["", "## File warnings"] + [f"- {w}" for w in warnings]
    lines += ["", "## Mermaid", "```mermaid", _mermaid(g), "```"]
    return "\n".join(lines)


def _mermaid(g) -> str:
    """A Mermaid version of the flowchart, so Claude can draw it in the chat."""
    def text(s: str) -> str:
        return re.sub(r'["\[\]{}()<>|#;]', " ", s).strip()[:80] or " "

    out = ["flowchart TD"]
    for n in g.nodes:
        kind = n.type.value if hasattr(n.type, "value") else str(n.type)
        label = text(n.label)
        if kind in ("start", "end"):
            out.append(f'    {n.id}(["{label}"])')
        elif kind in ("decision", "parallel_split", "parallel_join", "merge"):
            out.append(f'    {n.id}{{"{label}"}}')
        else:
            out.append(f'    {n.id}["{label}"]')
    for e in g.edges:
        arrow = f'-->|"{text(e.condition)}"|' if e.condition else "-->"
        out.append(f"    {e.source} {arrow} {e.target}")
    return "\n".join(out)


def _slug(s: str) -> str:
    return re.sub(r"[^A-Za-z0-9]+", "_", s).strip("_")[:60] or "process"


@server.tool()
def make_flowchart(file_paths: list[str], task: str = "", mode: str = "reconstruct") -> list:
    """Make an evidence-backed flowchart from process documents on this computer.

    Args:
        file_paths: Full paths of 1 to 20 files (PDF, Word, Excel, PowerPoint, CSV, text, e-mail, images, scans ...).
        task: Optional hint, for example "the purchase approval process".
        mode: "reconstruct" (only what the files say, default) or "propose" (also suggest an order for loose text).

    Returns the steps with the quote each one came from, the arrows and conditions, a YES / NO / NEEDS VISUAL CHECK
    flow check, open questions, a Mermaid diagram, and a picture of the BPMN flowchart.
    """
    pipe, res = _run(file_paths, task, mode)
    try:
        out: list = [_summary(res)]
        png = res.exports.get("bpmn_png")
        if png:
            out.append(Image(data=png, format="png"))
        return out
    finally:
        pipe.forget(res.job_id)


@server.tool()
def export_bpmn(file_paths: list[str], out_dir: str = "", task: str = "", mode: str = "reconstruct",
                overwrite: bool = False) -> str:
    """Make the flowchart and save it as files: BPMN 2.0 (.bpmn, opens in Camunda, Signavio, bpmn.io ...),
    PNG, SVG, PDF, JSON and an evidence report (Markdown).

    Args:
        file_paths: Full paths of 1 to 20 files.
        out_dir: Folder name inside the allowed output folder (by default Documents/ProcessAI Studio), or a full path
            inside it. Default: a folder named after the process.
        task: Optional hint, for example "the purchase approval process".
        mode: "reconstruct" (default) or "propose".
        overwrite: Replace files that already exist. Set it to true only after the user confirmed it.
    """
    root = _output_dir()
    target = _output_path(root / Path(out_dir).expanduser()) if out_dir.strip() else None
    pipe, res = _run(file_paths, task, mode)
    try:
        if not res.exports:
            errs = "; ".join(e["message"] for e in res.errors) or "nothing to export"
            return f"No files were saved: {errs}"
        g = res.graph
        name = _slug(g.title if g and g.title else Path(file_paths[0]).stem)
        folder = target or _output_path(root / name)
        # Check every file before saving the first one, so a refusal leaves nothing half-saved.
        todo = {_output_path(folder / f"{name}.{EXPORT_NAMES[key]}"): data
                for key, data in res.exports.items() if key in EXPORT_NAMES and data}
        existing = [p.name for p in todo if p.exists()]
        if existing and not overwrite:
            raise ToolError(f"Nothing was saved: these files already exist in {folder}: {', '.join(existing)}. "
                            "Ask the user whether to replace them (then use overwrite=true) or choose another out_dir.")
        folder.mkdir(parents=True, exist_ok=True)
        saved = []
        for path, data in todo.items():
            with path.open("wb" if overwrite else "xb") as f:
                f.write(data if isinstance(data, bytes) else str(data).encode("utf-8"))
            saved.append(str(path))
        fc = res.state.get("flow_check") or {}
        head = f"Saved {len(saved)} files to {folder}"
        if fc:
            head += f"\nFlow check: {fc.get('verdict', '?')} - {fc.get('summary', '')}"
        notes = [f"Note: {e['message']}" for e in res.errors]
        return "\n".join([head, *[f"- {p}" for p in saved], *notes])
    finally:
        pipe.forget(res.job_id)


@server.tool()
def flow_check(file_paths: list[str], task: str = "", mode: str = "reconstruct") -> str:
    """Check whether the flowchart made from these files can be trusted: a YES / NO / NEEDS VISUAL CHECK verdict
    with the reason for each check (structure valid, every step reachable, decisions labelled, steps backed by
    quotes, no contradictions between files).

    Args:
        file_paths: Full paths of 1 to 20 files.
        task: Optional hint, for example "the purchase approval process".
        mode: "reconstruct" (default) or "propose".
    """
    pipe, res = _run(file_paths, task, mode)
    try:
        fc = res.state.get("flow_check") or {}
        if not fc:
            errs = "; ".join(e["message"] for e in res.errors) or "no flowchart was made"
            return f"No flow check: {errs}"
        lines = [f"Flow check: {fc.get('verdict', '?')}", fc.get("summary", ""), ""]
        for c in fc.get("checks", []):
            mark = str(c.get("status", "pass" if c.get("passed") else "fail")).upper()
            detail = f": {c['detail']}" if c.get("detail") else ""
            lines.append(f"- [{mark}] {c.get('name', '')}{detail}")
        lines += [f"- note: {n}" for n in fc.get("notes", [])]
        return "\n".join(lines)
    finally:
        pipe.forget(res.job_id)


@server.tool()
def explain_step(file_paths: list[str], step: str, task: str = "", mode: str = "reconstruct") -> str:
    """Show where one step of the flowchart comes from: the file, the place in it, and the exact quote,
    and whether code confirmed that the quote really is in the file.

    Args:
        file_paths: Full paths of the same files used for the flowchart.
        step: The step number from make_flowchart (for example "3") or words from its label (for example "credit note").
        task: Optional hint, as for make_flowchart.
        mode: "reconstruct" (default) or "propose", as for make_flowchart.
    """
    pipe, res = _run(file_paths, task, mode)
    try:
        g = res.graph
        if g is None:
            return "No flowchart could be made from these files."
        node = None
        if step.strip().isdigit() and 1 <= int(step) <= len(g.nodes):
            node = g.nodes[int(step) - 1]
        else:
            hits = [n for n in g.nodes if step.lower().strip() in n.label.lower()]
            if len(hits) > 1:
                return "Several steps match; use the step number:\n" + "\n".join(
                    f"{g.nodes.index(n) + 1}. {n.label}" for n in hits)
            node = hits[0] if hits else None
        if node is None:
            return f"No step matches {step!r}. Steps:\n" + "\n".join(f"{i}. {n.label}" for i, n in enumerate(g.nodes, 1))
        files = {}
        ing = res.ingest
        for src in getattr(ing, "sources", []) or []:
            for b in src.block_ids:
                files[b] = src.filename
        status = node.evidence_status.value if hasattr(node.evidence_status, "value") else str(node.evidence_status)
        lines = [f"Step: {node.label}", f"Evidence status: {status}"]
        if node.lane:
            lines.append(f"Role: {node.lane}")
        if not node.evidence:
            lines.append("No quote: this step comes from the structure (for example start/end or numbering), not a sentence.")
        for e in node.evidence:
            where = ", ".join(x for x in (files.get(e.block_id, ""), e.locator) if x)
            check = "quote confirmed in the file" if e.verified else "quote NOT confirmed, please check"
            lines.append(f'- "{e.quote}" ({where}; {check})')
        outgoing = [e for e in g.edges if e.source == node.id]
        labels = {n.id: n.label for n in g.nodes}
        if outgoing:
            lines.append("Next: " + "; ".join(
                labels.get(e.target, e.target) + (f" if {e.condition}" if e.condition else "") for e in outgoing))
        return "\n".join(lines)
    finally:
        pipe.forget(res.job_id)


@server.tool()
def list_samples() -> str:
    """List the sample documents that come with ProcessAI Studio, with full paths, to try the other tools."""
    files = sorted(p for p in processai.SAMPLES_DIR.glob("*") if p.is_file())
    if not files:
        return f"No samples found in {processai.SAMPLES_DIR}"
    return "\n".join(str(p) for p in files)


def _check() -> int:
    """Terminal self-test: make a flowchart from a sample without Claude Desktop."""
    sample = processai.SAMPLES_DIR / "equipment_return_checklist.txt"
    _, res = _run([str(sample)], "", "reconstruct")
    ok = res.graph is not None and "bpmn" in res.exports
    print(_summary(res).split("## Mermaid")[0])
    print("Can read from:", *_input_dirs(), sep="\n  ")
    print("Saves into:", _output_dir())
    print("MCP server check:", "OK" if ok else "FAILED")
    print("Python for the Claude Desktop config:", sys.executable)
    print("Script for the Claude Desktop config:", Path(__file__).resolve())
    return 0 if ok else 1


if __name__ == "__main__":
    if "--check" in sys.argv:
        sys.exit(_check())
    server.run()
