# Changelog

## 1.0.1 (2026-12)

Windows install fix: `install.bat` no longer stops when Windows' installer (winget) fails.

- **Graphviz** is now downloaded as the official Windows ZIP into the app folder (`tools\graphviz`): no admin rights,
  no "Allow changes?" prompt, no setup program that can crash (fixes `0x8007029c : An assertion failure has occurred`).
  The download's SHA-256 fingerprint is checked. winget is tried only if that download fails, and if both fail the
  install still finishes with a clear note (only PDF/SVG/PNG flowchart downloads stay off).
- **Python 3.12**: if winget is missing or fails, it is downloaded from python.org (fingerprint checked) and installed
  for the current user only, without admin rights.
- **winget is optional**: a PC without it no longer stops the install.
- Downloading the app libraries is retried once if the connection drops.
- The app and `start.bat` find the private Graphviz copy automatically.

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
