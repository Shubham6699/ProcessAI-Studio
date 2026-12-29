# ProcessAI Studio in Claude Desktop (MCP)

ProcessAI Studio can also run as a local **MCP server** ([Model Context Protocol](https://modelcontextprotocol.io)), so you can use it straight from a chat in **Claude Desktop**:

> *"Make a flowchart from C:\Users\me\Documents\returns_sop.pdf and save it as BPMN."*

It uses the same offline engine as the app. It is an optional add-on: the app does not need it, and setting it up changes none of the app's files.

## Tools

| Tool | What it does |
|---|---|
| `make_flowchart` | Lists the steps with the quote each one came from, the arrows and conditions, the flow check, open questions, a Mermaid diagram and a picture of the BPMN flowchart |
| `export_bpmn` | Saves `.bpmn` (BPMN 2.0, opens in Camunda, Signavio, bpmn.io ...), PNG, SVG, PDF, JSON and the evidence report. Default folder: `Documents\ProcessAI Studio\<process name>`. Asks before replacing files that already exist |
| `flow_check` | Gives the **YES / NO / NEEDS VISUAL CHECK** verdict, with the reason for each check |
| `explain_step` | Shows where one step comes from: the file, the page and the exact quote, and whether code confirmed the quote really is in the file |
| `list_samples` | Lists the sample files that come with the app, to try it out |

## Privacy

- The server runs **on your computer**. Claude Desktop starts it and talks to it through stdin/stdout. It opens no network port and needs no account or API key.
- It reads a file only when Claude asks for it, and only supported document types from the [allowed folders](#choose-the-folders). It has the same limits as the app: 20 files, 25 MB each.
- It saves only into the allowed output folder. If a file already exists, nothing is saved and Claude is told to ask you first.
- The flowchart is made by the **offline rules engine**. The tool results (steps, quotes, picture) are sent to Claude in your chat, like anything else you share in Claude Desktop. Use only documents you are allowed to share.

## Set it up (about 5 minutes)

You need: ProcessAI Studio installed (see the [README](README.md#download-and-install-in-3-clicks-windows-1011)) and [Claude Desktop](https://claude.ai/download).

### 1. Install the MCP library

Open a terminal **in the app folder** (the folder with `app.py`) and run:

**Windows**
```bat
.venv\Scripts\python -m pip install -r requirements-mcp.txt
.venv\Scripts\python mcp_server.py --check
```

**macOS / Linux**
```bash
.venv/bin/python -m pip install -r requirements-mcp.txt
.venv/bin/python mcp_server.py --check
```

The check makes a flowchart from a sample file, shows the folders the server may use, and ends with:

```
MCP server check: OK
Python for the Claude Desktop config: E:\ProcessAI-Studio\.venv\Scripts\python.exe
Script for the Claude Desktop config: E:\ProcessAI-Studio\mcp_server.py
```

Keep these two paths for the next step.

### 2. Add it to Claude Desktop

In Claude Desktop, open **Settings → Developer → Edit Config**. This opens the file `claude_desktop_config.json`:

- Windows: `%APPDATA%\Claude\claude_desktop_config.json`
- macOS: `~/Library/Application Support/Claude/claude_desktop_config.json`

Paste the following, with **your two paths** from step 1. On Windows, write every `\` as `\\`:

```json
{
  "mcpServers": {
    "processai-studio": {
      "command": "E:\\ProcessAI-Studio\\.venv\\Scripts\\python.exe",
      "args": ["E:\\ProcessAI-Studio\\mcp_server.py"]
    }
  }
}
```

On macOS and Linux it looks like this: `"command": "/Users/me/ProcessAI-Studio/.venv/bin/python"` and `"args": ["/Users/me/ProcessAI-Studio/mcp_server.py"]`.

If the file already has an `"mcpServers"` block, add only the `"processai-studio": { ... }` entry inside it, with a comma after the entry before it.

### 3. Restart Claude Desktop

Quit Claude Desktop **completely** (on Windows, also right-click the tray icon and choose Quit), then open it again. **Settings → Developer** should now show `processai-studio` as *running*, and the tools are listed under the tools button in the chat box.

### 4. Try it

- *"List the ProcessAI samples and make a flowchart from the equipment return SOP."*
- *"Run the ProcessAI flow check on that file. Can I trust it?"*
- *"Where does step 3 come from?"*
- *"Export it as BPMN into a folder called returns."*

Always give Claude **full paths** to your files, such as `C:\Users\me\Documents\policy.docx`.

## Choose the folders

| | Default | Setting |
|---|---|---|
| Read from | Documents, Desktop and Downloads (the samples always work) | `PROCESSAI_INPUT_DIRS`: one or more folders, separated by `;` on Windows and `:` on macOS/Linux |
| Save into | `Documents\ProcessAI Studio` | `PROCESSAI_OUTPUT_DIR`: one folder |

Subfolders are included. A setting **replaces** the default, so list every folder you want. For the strictest setup, give one folder that holds only the documents you want to use with Claude.

Add the settings as `"env"` in `claude_desktop_config.json` (mind the comma after `]`), then quit and reopen Claude Desktop:

```json
{
  "mcpServers": {
    "processai-studio": {
      "command": "E:\\ProcessAI-Studio\\.venv\\Scripts\\python.exe",
      "args": ["E:\\ProcessAI-Studio\\mcp_server.py"],
      "env": {
        "PROCESSAI_INPUT_DIRS": "E:\\ProcessAI-Files\\Input",
        "PROCESSAI_OUTPUT_DIR": "E:\\ProcessAI-Files\\Output"
      }
    }
  }
}
```

## Troubleshooting

| Problem | Fix |
|---|---|
| `processai-studio` is not listed or shows *failed* | Check that both paths in the config exist, that every `\` is written as `\\`, and that the file is valid JSON (no comma after the last entry). Then quit Claude Desktop fully and reopen it. |
| `No module named 'mcp'` in the log | Step 1 was skipped or run with another Python. Run it again with `.venv\Scripts\python`, exactly as shown. |
| `No module named 'processai'` | The `args` path must point to `mcp_server.py` inside the app folder. Do not copy the file somewhere else. |
| "File not found" or "Use a full path" | Give Claude the complete path of the file, including the drive letter. |
| "outside the allowed input folders" or "outside the allowed output folder" | Move the file into an allowed folder, or [add its folder](#choose-the-folders). |
| "these files already exist" | Tell Claude to replace them, or to save into another folder. |
| PDF/SVG/PNG flowchart files are missing | Graphviz is not installed. The BPMN files (`.bpmn`, `.bpmn.png`, `.bpmn.svg`, `.bpmn.pdf`) are still saved. Run `install.bat` again to get Graphviz. |

Logs are in **Settings → Developer → processai-studio → Open Logs Folder** (Windows: `%APPDATA%\Claude\logs\mcp-server-processai-studio.log`).

## Remove it

Delete the `"processai-studio"` entry from `claude_desktop_config.json` and restart Claude Desktop. The app keeps working without it.
