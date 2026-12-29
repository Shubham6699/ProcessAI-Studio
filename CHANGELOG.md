# Changelog

## 1.1.1 (2026-12)

**Security and privacy update for the Claude Desktop add-on.** The app itself is unchanged.

- The MCP server reads files only from allowed folders: Documents, Desktop and Downloads by default, plus the samples.
  Set `PROCESSAI_INPUT_DIRS` to use other folders or just one. `..` and links cannot lead out of them.
- `export_bpmn` saves only into `Documents/ProcessAI Studio` by default. Set `PROCESSAI_OUTPUT_DIR` to change it.
- Only supported document types are read, so keys, scripts and programs are refused.
- Existing exports are no longer replaced silently: `export_bpmn` stops and Claude is told to ask you first.
- `python mcp_server.py --check` shows the allowed folders.
- README: clearer section on what stays local and what Claude sees. `.gitignore`: more credential, log and private files.

**If you update from 1.1.0:** files outside those folders, for example directly on `E:\`, are refused until you add their
folder to `PROCESSAI_INPUT_DIRS`, and exporting straight to the Desktop needs `PROCESSAI_OUTPUT_DIR`. See [MCP.md](MCP.md).

## 1.1.0 (2026-12)

**Use ProcessAI Studio from Claude Desktop (MCP server).** An optional add-on: the app and its install are unchanged.

- New `mcp_server.py`: a local [MCP](https://modelcontextprotocol.io) server with five tools that reuse the app's
  offline engine:
  - `make_flowchart`: steps with their source quotes, arrows and conditions, flow check, open questions, a Mermaid
    diagram and a picture of the BPMN flowchart.
  - `export_bpmn`: saves BPMN 2.0, PNG, SVG, PDF, JSON and the evidence report to a folder.
  - `flow_check`: the YES / NO / NEEDS VISUAL CHECK verdict with the reason for each check.
  - `explain_step`: the file, place and exact quote behind one step, and whether code confirmed the quote.
  - `list_samples`: the sample files, to try it.
- Runs on your computer over stdin/stdout: no network port, no account; files are read only when Claude asks.
  Same limits as the app (20 files, 25 MB each). `python mcp_server.py --check` tests it without Claude Desktop.
- `requirements-mcp.txt` (the official MCP Python SDK, `mcp` v2) is installed separately, only if you want the
  add-on. CI installs it and runs the new tests.
- Setup guide for Windows, macOS and Linux: [MCP.md](MCP.md), linked from the README.

## 1.0.0 (2026-12)

First public release. Installed and run on your own computer: fully offline, no online service.

- **One-click install** for Windows 10/11 (`install.bat`, `start.bat`, `uninstall.bat`, desktop shortcut with icon)
  and `install.sh` / `start.sh` for macOS and Linux.
- **Offline rules engine only**: fully offline, nothing to download besides the app. The online demo and the hosted
  Gemini engine were removed.
- **Local AI (Ollama) and chat with your documents** are built and tested but switched off: on normal laptops a
  local model takes many minutes per document. Planned for v2.0.
- **Long documents**: whole sentences in boxes (flowchart and BPMN), numbered chapter headings are no longer read as
  steps, words broken by hyphenation are joined, hidden characters that broke the SVG download are removed, empty
  boxes say why, BPMN is always in the downloads.
- **Clear** button resets files and results; uploads up to 25 MB per file and 20 files.
- CAD files (.dwg, .dxf, .step ...) get a clear "Export to PDF" hint.
- **More file types**: any file can be uploaded; added HTML, e-mail, RTF, ODT, YAML, BMP/GIF/TIFF and old Office
  formats (.doc, .xls, .ppt). Unreadable files are skipped with a clear message.
- **Scanned documents** and photos of documents are read with offline OCR and marked for checking.
- **Privacy**: no telemetry, BPMN viewer bundled (no CDN), app bound to 127.0.0.1, jobs cleared from memory
  automatically and on demand (Clear button), safe XML parsing (defusedxml), zip-bomb and huge-image
  limits, no error details shown in the browser.
- Samples moved to `samples/` (plus a scanned SOP, an old .doc and a 9-page engineering change procedure);
  Dockerfile and secret templates removed.

## 0.6.0 and earlier

BPMN picture downloads and layout, BPMN swimlanes, flow check verdict, contradiction flags, multi-domain
benchmark, offline diagram and blueprint reading, LangGraph pipeline with human approval.
