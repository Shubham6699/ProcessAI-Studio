# ProcessAI Studio v1.0.0 — Release Design

Date: 2026-12-12 · Owner: Shubham Gunjal · Base: v0.6.0 (commit `1c69f69`)

## 1. Intent

ProcessAI Studio turns uploaded documents (SOPs, tables, blueprints, scans, ...) into an
evidence-backed process flowchart: every step cites a quote from the sources, and the result
downloads as PDF, SVG, PNG, JSON or BPMN. v1.0.0 is the **final, public portfolio release**
for the owner's job search. It must be solid, clean, easy for a non-technical Windows user to
install, and cost **nothing** for the owner or any user.

Success = a recruiter can (a) click a live demo, or (b) download the ZIP, double-click
`install.bat`, then a desktop icon, and get a flowchart from a sample file without typing
anything. The repo reads as professional engineering work.

## 2. Goals

1. One-click Windows 10/11 install (`install.bat`, `start.bat`, `uninstall.bat`).
2. `install.sh` / `start.sh` for macOS and Linux.
3. `samples/` with made-up files that give good offline flowcharts.
4. Gemini path tested (mocked; real-key check is an optional owner step).
5. Professional README.
6. Repo hygiene, v1.0.0, GitHub Release with zip.
7. Free live demo on Streamlit Community Cloud, offline mode only.
8. Publish to the owner's public repo `ProcessAI-Studio` — **only after the owner has tested
   the release zip on their own Windows laptop and said go**.
9. Upload accepts any file; more formats read (incl. old Office and scanned documents).

## 3. Non-goals

- No new extraction features beyond file-format coverage and scanned-text reading.
- No code signing, no installer .exe, no Docker.
- No accounts, no access gate, no hosted API key.

## 4. Anti-goals (failure even if it "works")

- Any cost to the owner or users (paid hosting/API/certificate).
- The owner's API key anywhere; any user key written to disk.
- Any data collection: analytics, telemetry, logging file contents, uploads written to disk.
- Offline mode needing internet after install (e.g. CDN assets).
- Breaking existing behaviour: every existing test must keep passing after every step.
- The user having to type in PowerShell/terminal on Windows.

## 5. Constraints

- Python 3.12, Streamlit, Graphviz, LangGraph/LangChain, google-genai (existing stack).
- Free and offline libraries only; keep install size small (no LibreOffice install).
- Owner tests Windows parts manually; this environment is Linux. Untestable items must be
  listed with exact steps and expected output.
- Work method: brainstorm → plan → execute one step at a time, run pytest after each step and
  stop for the owner's go-ahead; root-cause debugging; verification before claiming done.

## 6. Approaches considered (packaging)

| Approach | Trade-offs | Decision |
|---|---|---|
| **A. Batch scripts + winget + venv** | Free, ~2 MB download, transparent; first install 5–10 min, needs internet once | **Chosen** (owner's spec) |
| B. PyInstaller single .exe | 500 MB+, unsigned exe flagged by antivirus; fix needs paid cert | Rejected (cost, trust) |
| C. Docker | Needs Docker Desktop, restart, technical | Rejected (not one-click) |

## 7. Decided design

### 7.1 Windows install (`install.bat`)
- Runs from its own folder (`cd /d "%~dp0"`), works in nested/space-containing paths.
- Steps with numbered progress lines (`[1/5] Checking winget ... OK`):
  1. winget present? Else clear error + link to App Installer, pause.
  2. Python 3.12 present (`py -3.12` or `python` reporting 3.12)? Else
     `winget install -e --id Python.Python.3.12 --silent --accept-package-agreements --accept-source-agreements`.
  3. Graphviz `dot` present (PATH or default install dir)? Else winget install Graphviz the same way.
  4. `.venv` exists and is healthy? Else (re)create; `pip install -r requirements.txt`.
  5. Desktop shortcut "ProcessAI Studio" → `start.bat`, with bundled `.ico`.
  Then a ~10 s self-check (imports + Graphviz render) before printing "Done".
- Mentions the "Allow changes?" prompt before winget installs, and that the first install takes 5–10 min.
- Clear failure messages (no internet, no winget, pip failure), always `pause` before closing.
- Idempotent: re-running skips completed steps; rebuilds a broken/half-finished `.venv`.
- After a fresh winget install, newly installed tools may not be on PATH in the same window:
  the script resolves them via known install locations instead of relying on PATH.

### 7.2 `start.bat`
- Starts minimized; window text: "Keep this window open while using ProcessAI Studio. Close it to stop the app."
- Runs Streamlit bound to `127.0.0.1` only, usage stats off, opens the browser automatically.
- If the app is already running on its port, just opens the browser.

### 7.3 `uninstall.bat`
- Removes `.venv` and the desktop shortcut; leaves Python/Graphviz installed and says so.

### 7.4 macOS / Linux
- `install.sh`: same flow; if Python 3.12 or Graphviz missing, prints the exact command
  (`brew install ...` / `sudo apt install ...`) and stops, rather than using sudo itself.
- `start.sh`: starts the app on 127.0.0.1 and opens the browser. Documented in README.

### 7.5 App
- Sidebar: Offline (default) or Gemini. Gemini shows one password box "Your Gemini API key
  (used for this session only, never saved)" and a Google AI Studio link. Key lives only in
  Streamlit session memory; never written to disk, logs, errors or exports.
- Remove hosted-key + access-code path, `.streamlit/secrets.toml.example`, `.env.example`.
- Live demo: Gemini option hidden (controlled by a setting/env var on the demo deployment).
- Security fixes: defusedxml for Office XML parsing; finished jobs cleared from memory
  automatically; bpmn-js viewer bundled locally (no CDN).
- Version 1.0.0; GitHub link points to the owner's repo. The owner's GitHub username is not
  known yet and no repo exists: use one clearly marked placeholder (`GITHUB_OWNER`) defined in a
  single place and replaced everywhere at publish time (links only, so no retest needed).

### 7.5a Optional "Local AI (Ollama)" mode (added after design review, owner approved)
- Third engine in the sidebar: Offline rules · Local AI (Ollama) · Gemini (your key).
- **Auto-detect (owner request):** on start the app checks for Ollama on `127.0.0.1:11434`.
  If it is running and has a usable model, "Local AI" is preselected; otherwise "Offline rules"
  is preselected. The user can always switch. A model dropdown lists the models already
  installed in the user's Ollama (owner already has Ollama), with the recommended model first.
- Fully local and free: text never leaves the computer; no key.
- `install.bat` asks once: "Install local AI? Needs about 3 GB of disk and 8 GB RAM. Optional.
  [Y/N]". Yes → install Ollama with winget (silent flags, only if missing) and pull one small
  model; No → skipped, everything else works. Re-running install.bat offers it again if skipped.
  `install.sh` prints the commands instead.
- No model is bundled in the zip or the repo.
- Model *(builder's call, checked against current releases at build time)*: one small model
  with a permissive license (e.g. Apache-2.0), ~2–3 GB, that handles structured JSON output.
- Reuses the existing LLM pipeline (same evidence rules, validation and repair as Gemini),
  through a provider that talks to Ollama on `127.0.0.1` only.
- If Ollama isn't running/installed, the option shows a clear message and how to install it.
- Hidden on the live demo.
- Mocked tests in CI; real-model quality can't be measured in the build environment (model
  downloads blocked), so the owner can run one sample / the benchmark on the laptop. Expect
  minutes per document on a CPU-only laptop; README says so.
- uninstall.bat leaves Ollama installed (other apps may use it) and says how to remove the model.

### 7.5b "Chat with your documents" (owner request, local AI)
- A Chat tab: ask questions about the uploaded files, answered by the local Ollama model
  (also works with Gemini when that is selected; not available in Offline rules mode, where the
  tab explains it needs Local AI).
- Every answer cites quotes from the files (file + page/row), like flowchart steps; if the
  files don't contain the answer, it says so instead of guessing.
- Finding the relevant passages: offline keyword search over the parsed text (no extra
  download); small files are sent whole. *(builder's call)*
- Chat history lives in session memory only; cleared with a button and when the browser tab
  closes. Nothing written to disk. Hidden on the live demo.
- Can optionally use the generated flowchart as context ("why is step 4 there?").
- Mocked tests in CI; owner tests with real Ollama on the laptop.

### 7.6 File types
- Uploader accepts any file.
- Already supported: PDF, DOCX, XLSX, PPTX, CSV/TSV, TXT/MD/JSON/XML/BPMN/LOG, PNG/JPG/WEBP.
- Add: HTML, EML, YAML, RTF, ODT, BMP/TIFF/GIF.
- Old Office: `.xls` via `xlrd`; `.doc` and `.ppt` text via `olefile`-based readers (text only).
  If LibreOffice is already installed, use it headless for conversion instead (better fidelity).
  Never install LibreOffice.
- Unknown types: decode as text if it is text; otherwise skip with
  "Couldn't read <name>: this file type isn't supported. Try saving it as PDF." Other files continue.
- Size limit stays 25 MB/file.

### 7.7 Scanned documents
- PDF pages with no real text layer and photos of documents are OCR'd offline (RapidOCR,
  already installed) into text and processed like normal text.
- Evidence from OCR is marked "from scanned page N (recognized text, please check)".
- A scanned version of the SOP sample is added and tested.
- Known limit: OCR strongest for English; German umlauts may have small errors.

### 7.8 Privacy (no data collected)
- `gatherUsageStats = false` kept, with a test guarding it.
- A test asserts no external URLs are loaded at runtime in offline mode (no CDN).
- Uploads processed in memory only; no logging of contents.
- Gemini mode is the only exception, user-chosen: text goes to Google under the user's key;
  README quotes Google's current free-tier data-use terms.
- Live demo note: "Hosted by Streamlit Community Cloud, which has its own privacy policy.
  For full privacy, install locally."

### 7.9 Samples
`samples/`: equipment return SOP (PDF), order fulfilment routes (CSV), inspection cell
blueprint (PDF/PNG), employee onboarding (TXT), purchase request policy (DOCX), plus a
scanned SOP. *(builder's call)* All files currently in `sample_data/` stay, including
`incident_triage_flowchart.png` and `equipment_return_checklist.txt`, because benchmark gold
files and tests use them; the folder is renamed, nothing removed. All synthetic. Each verified to produce a clean offline flowchart (test).

### 7.10 Gemini testing
- Mocked tests: request shape, wrong key, quota exceeded, timeout → clear messages; typical
  response → correct flowchart; key never appears in logs/errors/exports.
- Not verified here: real model quality. Optional owner step: paste a free key in the app on
  the laptop (session only), run one sample; exact steps + expected result provided.
  If skipped, README states "Gemini mode tested with simulated responses".

### 7.11 README
Order: pitch + badges + GIF → Try online (with hosting note) → Download and install in 3
clicks (SmartScreen "More info → Run anyway", "Allow changes?", 5–10 min first install) →
usage & file types → optional free Gemini key (current terms checked) → privacy →
architecture (Mermaid) → tests → Mac/Linux → uninstall → MIT license.
Screenshots/GIF captured in this environment with a headless browser.

### 7.12 Repo hygiene & release
- `sample_data/` → `samples/` (update all references and tests).
- Remove Dockerfile. Keep benchmark and CI workflow (badge).
- `.gitignore`: `.venv/`, outputs, caches, `*.key`, secrets/env files.
- *(builder's call)* Keep the existing git history (it shows how the project grew), after a
  secret scan of the full history; rewrite only if the scan finds something.
- Version 1.0.0 everywhere; CHANGELOG.
- Release flow: build release zip → put in project files → owner tests on laptop → owner says
  go → connect GitHub → push to public `ProcessAI-Studio` → GitHub Release v1.0.0 with zip →
  owner deploys the Streamlit demo following exact steps from the builder (needs the owner's
  own Streamlit account; can't be done from the build environment).
- *(builder's call)* The README's "Try online" link is added in a small follow-up commit once
  the demo URL exists; the section is left out of the tested zip and added after deploy.

## 8. Left to the builder

- Exact script internals, icon artwork, port number, job-expiry duration, test file layout,
  how the demo flag is named, how tests are sped up (without removing any).
