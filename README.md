# ProcessAI Studio

**Turn process documents into an evidence-backed flowchart. Free, private, and fully offline: your files never leave your computer.**

Upload SOPs, policies, spreadsheets, slides, e-mails, scanned pages, blueprints or old flowchart images, click **Generate flowchart**, and download the result as **PDF, SVG, PNG, JSON or BPMN 2.0**. Every step and every arrow quotes the sentence in your files it came from, so you can check it instead of trusting it. ProcessAI Studio is installed on your own computer; there is no online service and no account.

[![CI](https://github.com/Shubham6699/ProcessAI-Studio/actions/workflows/ci.yml/badge.svg)](https://github.com/Shubham6699/ProcessAI-Studio/actions/workflows/ci.yml)
![Python 3.12](https://img.shields.io/badge/python-3.12-blue) ![LangGraph](https://img.shields.io/badge/orchestration-LangGraph-1C3C3C) ![BPMN 2.0](https://img.shields.io/badge/export-BPMN%202.0-orange) ![Cost: free](https://img.shields.io/badge/cost-free-brightgreen) ![License: MIT](https://img.shields.io/badge/license-MIT-green)

<p align="center"><img src="docs/images/demo.gif" width="85%" alt="Pick a sample, click Generate flowchart, get a flowchart with a flow check"></p>

## What it does

| | |
|---|---|
| **Offline rules engine** | No AI, nothing extra to download, works right after install and without internet. It reads numbered steps, *If / Otherwise* branches, *return to step N* loops, route tables, and boxes and arrows in diagrams. |
| **Evidence on every step and arrow** | Each element cites a file, a location and a verbatim quote. Code, not the model, checks the quote really exists. |
| **Flow check: YES / NO / NEEDS VISUAL CHECK** | A plain verdict with reasons: structure valid, every step reachable, decisions labelled, steps backed by quotes, no contradictions between files. |
| **Human approval** | Approve or request changes with your name. Approved exports are stamped *APPROVED by X on date*; any edit resets to draft. |
| **Almost any document** | PDF (also scanned), Word, Excel, PowerPoint (new and old formats), CSV, text, HTML, e-mail, RTF, OpenDocument and pictures. Full list: [Supported files](#supported-files). |
| **Honest about gaps** | Missing information becomes an open question, never an invented step. |

<p align="center"><img src="docs/images/sop_flowchart.png" width="55%" alt="Flowchart generated from the sample SOP, one lane per role"></p>

## Supported files

Upload up to **20 files at once, 25 MB each (200 MB in total)**. Several files about the same process are read together: steps are merged, and places where the files disagree are flagged.

| Kind | File types | Notes |
|---|---|---|
| PDF | `.pdf` | Text PDFs and **scanned** PDFs (read with offline text recognition, marked *"recognized text, please check"*). Drawings inside a PDF are also kept as a picture. Up to 60 pages per file. |
| Word | `.docx`, `.doc` (Word 97-2003), `.rtf`, `.odt` | Text and tables. Old `.doc` is read as text only. |
| Excel | `.xlsx`, `.xls` (Excel 97-2003), `.csv`, `.tsv` | Route tables (Step, Activity, Role, Next) become flowcharts directly. |
| PowerPoint | `.pptx`, `.ppt` (PowerPoint 97-2003) | Slide text and tables. |
| Text | `.txt`, `.md`, `.markdown`, `.json`, `.xml`, `.yaml`, `.yml`, `.log`, `.bpmn` | Other plain-text files are read as text too. |
| Web and e-mail | `.html`, `.htm`, `.eml` | Visible text only; scripts are ignored. |
| Pictures | `.png`, `.jpg`, `.jpeg`, `.webp`, `.bmp`, `.gif`, `.tif`, `.tiff` | Photos of documents, scans, and flowchart or blueprint pictures (read with offline text recognition). |

**Not supported** (the file is skipped with a message, the other files still work):

- **CAD and 3D model files** such as `.dwg`, `.dxf`, `.step`/`.stp`, `.iges`, `.stl`, `.jt`, CATIA, SolidWorks, Creo, NX and Inventor files. **Workaround:** in your CAD program choose *File → Export to PDF* (or save the drawing as PNG) and upload that.
- Password-protected or damaged files: save an unprotected copy first.
- Visio (`.vsdx`), Apple Pages/Numbers/Keynote, ZIP archives, audio and video: save as PDF first.
- Macro files (`.docm`, `.xlsm`, `.pptm`): save as `.docx`, `.xlsx` or `.pptx` (or PDF) first.

## Download and install in 3 clicks (Windows 10/11)

1. On this page click **Code → Download ZIP**, then unzip it anywhere (for example into *Documents*).
2. Open the unzipped folder and double-click **`install.bat`**.
3. When it says *Done*, double-click **ProcessAI Studio** on your desktop. Your browser opens the app.

What to expect the first time:

- **"Windows protected your PC" (SmartScreen).** Click **More info → Run anyway**. This appears because the project is free and its scripts are not signed with a paid certificate. You can read every line of `install.bat` before running it.
- **"Do you want to allow this app to make changes?"** Click **Yes**. This appears only if Python 3.12 or Graphviz (which draws the flowcharts) are missing and get installed with Windows' own installer, *winget*.
- **The first install takes about 5–10 minutes** (it downloads the app's libraries). Later starts take seconds. Running `install.bat` again is safe: finished steps are skipped.
- The app runs only on your computer (`http://localhost:8501`). A small minimized window says *"Keep this window open while using ProcessAI Studio. Close it to stop the app."*

**Uninstall:** double-click `uninstall.bat` (removes the app's private Python environment and the desktop shortcut), then delete the folder. Python and Graphviz stay installed because other programs may use them.

### macOS and Linux

Install Python 3.12 and Graphviz first (`brew install python@3.12 graphviz` or `sudo apt install python3.12 python3.12-venv graphviz`), then in the unzipped folder run:

```bash
bash install.sh     # checks everything, creates .venv, runs a self-check
bash start.sh       # starts the app and opens the browser
```

`install.sh` tells you the exact command if something is missing.

## Try it with the sample files

All samples in [`samples/`](samples) are made up; no real company data. In the app, pick them from **"…or try synthetic sample files"**.

| File | Shows |
|---|---|
| `equipment_return_sop.pdf` | 2-page SOP: roles become swimlanes, two decisions, a repair loop |
| `engineering_change_procedure.pdf` | 9-page engineering change procedure: numbered chapters, 31 steps, 6 decisions, tables, hyphenated words |
| `equipment_return_sop_scanned.pdf` | The same SOP as a **scan** with no text layer, read with offline OCR |
| `order_fulfilment_routes.csv` | Route table (Step, Activity, Role, Next) |
| `inspection_cell_blueprint.pdf` / `.png` | **Blueprint** with stations and PASS/FAIL arrows |
| `purchase_request_policy.docx` | Approval policy with a 10,000 EUR threshold |
| `laptop_repair_procedure.doc` | Old Word 97-2003 file |
| `employee_onboarding.txt` | Bullet checklist |
| `incident_triage_flowchart.png` | An existing flowchart **picture**, redrawn as an editable model |
| `equipment_return_checklist.txt` | Upload together with the SOP to see a **contradiction** flagged |

## Security and privacy

**The app** (what you start from the desktop):

- **Nothing is collected.** No analytics, no tracking, no accounts. Streamlit's usage statistics are switched off, and a test keeps them off.
- **Your files never leave your computer.** The app listens only on `127.0.0.1` (this computer), and the BPMN viewer is bundled, so nothing is loaded from the internet. After installation, the app works with no internet connection.
- Uploaded files are processed in memory, never saved or logged, and cleared automatically after 30 minutes. The **Clear** button next to *Generate flowchart* removes your files and results immediately.
- Files are checked before reading: size and page limits, "zip bomb" and huge-image protection, and safe XML parsing.

**With Claude Desktop** (the optional [MCP add-on](#use-with-claude-desktop-mcp)):

- **What Claude sees:** the flowchart is still made on your computer, but the tool results (steps, quotes from your documents and the diagram) are sent to Claude as part of your chat. Use only documents you are allowed to share.
- The server talks to Claude Desktop locally through stdin/stdout. It opens no network port, and there is no public server.
- It needs no API key or credentials from the developer. You use your own Claude account in Claude Desktop.
- It reads only supported document types from allowed folders (Documents, Desktop and Downloads by default), saves only into one output folder, and does not replace existing files unless told to. You can [change the folders](MCP.md#choose-the-folders).

## Use with Claude Desktop (MCP)

ProcessAI Studio also works as a local **MCP server**, so you can make flowcharts straight from a chat in [Claude Desktop](https://claude.ai/download): *"Make a flowchart from C:\Users\me\Documents\returns_sop.pdf and save it as BPMN."* It uses the same offline engine, runs on your computer, and is an optional add-on: the app does not need it.

Tools: `make_flowchart`, `export_bpmn`, `flow_check` (YES / NO / NEEDS VISUAL CHECK), `explain_step` (the source quote behind a step) and `list_samples`.

Setup in short: run `.venv\Scripts\python -m pip install -r requirements-mcp.txt`, add the server to Claude Desktop's config, and restart Claude Desktop. **Step-by-step guide: [MCP.md](MCP.md).**

## How it works

```mermaid
flowchart LR
  UI[Streamlit app<br/>upload, generate, inspect,<br/>approve, download] --> P

  subgraph P[LangGraph pipeline]
    direction TB
    PS[parse_sources<br/>30+ file types, OCR for scans] --> PL[plan_task<br/>bounded sections]
    PL --> EX[extract_section]
    EX -->|more sections| EX
    EX --> MG[merge_graph]
    MG --> VA[validate<br/>quote check + graph rules]
    VA -->|errors, at most 2x| RP[repair_graph]
    RP --> VA
    VA --> RE[render_export<br/>flow check + exports]
    RE --> RG{{review_gate<br/>human approval}}
    RG -->|edit| VA
    RG -->|approve| FI[finalize<br/>approved exports]
  end

  EX -.-> ENG[(Offline rules engine<br/>+ OCR for scans)]
  RP -.-> ENG
```

LangGraph runs the chain of steps above, including the *repair and check again* loop and the pause for human approval. The offline engine reads structure: numbered steps, *If / Otherwise* branches, *return to step N* loops, route tables, and shapes and arrows in diagrams. More detail: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

| Part | Code |
|---|---|
| Typed process graph with evidence and review state | [`schema.py`](processai/schema.py) |
| File reading, budgets, OCR for scans | [`ingest.py`](processai/ingest.py), [`formats/`](processai/formats) |
| Offline rules and diagram reader | [`heuristic.py`](processai/heuristic.py), [`diagram.py`](processai/diagram.py) |
| Local AI engine and chat (switched off in v1.0, planned for v2.0) | [`provider.py`](processai/provider.py), [`chat.py`](processai/chat.py) |
| Evidence check, validation, flow check | [`evidence.py`](processai/evidence.py), [`validate.py`](processai/validate.py), [`flowcheck.py`](processai/flowcheck.py) |
| LangGraph orchestration | [`orchestration/`](processai/orchestration) |
| Graphviz, BPMN 2.0, evidence report | [`render.py`](processai/render.py), [`exporters/`](processai/exporters) |

## Accuracy (benchmark)

33 synthetic documents covering 10 processes in 10 industries. The correct answers come from the process definitions in [`benchmarks/make_bench.py`](benchmarks/make_bench.py), never from the app's output. Scores run from 0 to 1 (1 = perfect). **Offline rules engine, measured on v1.0.0:**

| Document type | Docs | Steps found | Arrows correct | Decisions | Evidence precision |
|---|---|---|---|---|---|
| Numbered SOP (Word) | 4 | 1.00 | 1.00 | 1.00 | 1.00 |
| Numbered SOP (PDF) | 3 | 0.97 | 0.91 | 1.00 | 1.00 |
| Numbered SOP (text) | 3 | 1.00 | 1.00 | 1.00 | 1.00 |
| Route table (CSV) | 5 | 1.00 | 1.00 | 1.00 | 1.00 |
| Flowchart picture (OCR) | 6 | 1.00 | 0.98 | 1.00 | n/a¹ |
| **Free-flowing prose** | 6 | **0.46** | **0.16** | 0.00 | 1.00 |
| App samples (mixed) | 6 | 0.95 | 0.84 | 0.67 | 0.83 |
| **All** | **33** | **0.89** | **0.81** | **0.76** | **0.79** |

¹ Text read from a picture can't be checked against a text layer, so a person confirms it visually.

**Read this honestly:** the offline engine is excellent when a document has structure, and weak on normal prose, which is what the Local AI engine in version 2.0 is for. It was developed alongside these files, so this is not a blind test.

## Run the tests

```bash
pip install -r requirements-dev.txt
pytest            # about a minute, fully offline
ruff check .
```

GitHub Actions runs the tests, the offline benchmark and a BPMN validation with [bpmn-moddle](https://github.com/bpmn-io/bpmn-moddle) on every push.

The Local AI code that is switched off in v1.0 is still tested, against a fake local Ollama server.

## Limitations

- Offline rules work best on structured documents (numbered steps, tables, diagrams). For free-flowing prose they only *propose* an order, marked for review.
- Old .doc and .ppt files are read as text only (no pictures from inside them). If LibreOffice is already installed, it is used automatically for a more faithful conversion.
- Text recognition (OCR) is strongest for English; German umlauts may have small errors. Results read from scans are marked *"recognized text, please check"*.
- Very big flowcharts (more than 60 steps) are not previewed as BPMN in the app, but the BPMN files are always in the downloads.
- Review state lives in memory for the browser session; there are no saved projects.

## Roadmap

- **v1.0:** Offline rules engine, fully offline, any document type listed above.
- **v1.1 (this release):** Use it from Claude Desktop through a local MCP server ([MCP.md](MCP.md)), limited to the folders you allow (v1.1.1).
- **v2.0 (planned):** optional **Local AI** with [Ollama](https://ollama.com), a free AI model on your own computer, to understand free-flowing text, plus **chat with your documents** with answers that quote your files. The code is already in this repository and tested, but switched off, because on normal laptops a local model still takes many minutes per document.

## License

MIT, see [LICENSE](LICENSE). The bundled BPMN viewer is [bpmn-js](https://github.com/bpmn-io/bpmn-js) under the bpmn.io license (see [`processai/exporters/static/bpmn-js/`](processai/exporters/static/bpmn-js)). All sample and benchmark documents are synthetic.
