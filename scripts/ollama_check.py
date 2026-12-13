"""Diagnose Local AI (Ollama) problems step by step. Run from the app folder:

    .venv\\Scripts\\python scripts\\ollama_check.py            (Windows)
    .venv/bin/python scripts/ollama_check.py              (macOS / Linux)

Optional: --model NAME to test one model. It sends only a tiny made-up text to Ollama on this computer.
Copy everything it prints and send it along with your bug report.
"""

from __future__ import annotations

import argparse
import json
import sys
import time
import urllib.error
import urllib.request
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from processai.compact import Extraction  # noqa: E402
from processai.provider import (  # noqa: E402
    OLLAMA_HOST,
    OllamaProvider,
    ProviderError,
    _ollama_error_text,
    inline_schema,
    ollama_status,
    pick_default_model,
)

OPENER = urllib.request.build_opener(urllib.request.ProxyHandler({}))
HOST = OLLAMA_HOST
SAMPLE = "Onboarding\n\n1. HR sends the welcome e-mail.\n2. IT prepares the laptop.\n3. The manager introduces the team."


def call(path: str, body: dict | None = None, timeout: float = 600) -> tuple[str, str, float]:
    t0 = time.time()
    req = urllib.request.Request(f"{HOST}{path}", data=None if body is None else json.dumps(body).encode(),
                                 headers={"Content-Type": "application/json"}, method="GET" if body is None else "POST")
    try:
        with OPENER.open(req, timeout=timeout) as r:
            return "OK", r.read().decode("utf-8", "replace"), time.time() - t0
    except urllib.error.HTTPError as exc:
        return f"HTTP {exc.code}", _ollama_error_text(exc), time.time() - t0
    except Exception as exc:
        return "FAILED", f"{exc.__class__.__name__}: {exc}", time.time() - t0


def main(argv: list[str] | None = None) -> int:
    global HOST
    ap = argparse.ArgumentParser()
    ap.add_argument("--model")
    ap.add_argument("--host", default=OLLAMA_HOST, help=argparse.SUPPRESS)  # for tests
    args = ap.parse_args(argv)
    HOST = args.host
    print(f"Python {sys.version.split()[0]} on {sys.platform}")
    st = ollama_status(host=HOST)
    print("Ollama running:", st["running"], "| models:", ", ".join(st["models"]) or "(none)")
    if not st["running"]:
        print("-> Start Ollama and run this again.")
        return 1
    print("Ollama version:", call("/api/version")[1])
    default = pick_default_model(st["models"])
    print("App would pick by default:", default)
    models = [args.model] if args.model else [default] if default else []
    for model in models:
        print(f"\n=== {model} ===")
        status, text, _ = call("/api/show", {"model": model})
        if status == "OK":
            info = json.loads(text)
            print("capabilities:", info.get("capabilities"), "| details:", info.get("details", {}).get("parameter_size"),
                  info.get("details", {}).get("quantization_level"))
        caps = json.loads(text).get("capabilities", []) if status == "OK" else []
        msgs = [{"role": "user", "content": "Reply with the single word OK."}]
        base = {"model": model, "messages": msgs, "stream": False, **({"think": False} if "thinking" in caps else {})}
        schema = inline_schema(Extraction.model_json_schema())
        tests = [
            ("1 graphics card (GPU)", {**base, "options": {"num_ctx": 4096}}),
            ("2 processor only (CPU)", {**base, "options": {"num_ctx": 4096, "num_gpu": 0}}),
            ("3 CPU + JSON schema", {**base, "format": schema, "options": {"num_ctx": 4096, "num_gpu": 0}}),
        ]
        for name, body in tests:
            status, text, dt = call("/api/chat", body)
            if status == "OK":
                text = (json.loads(text).get("message") or {}).get("content", "")[:80].replace("\n", " ")
            print(f"{name:26s} {status:9s} {dt:6.1f}s  {text}")
        status, text, _ = call("/api/ps")
        if status == "OK":
            for m in json.loads(text).get("models", []):
                print(f"loaded: {m.get('name')} size={m.get('size', 0) / 1e9:.1f} GB vram={m.get('size_vram', 0) / 1e9:.1f} GB")
        t0 = time.time()
        prov = OllamaProvider(model_id=model, host=HOST)
        try:
            ext = prov.extract(task="", mode="reconstruct", blocks_text=f"[S1-b1]\n{SAMPLE}", images=[], existing=[],
                               chunk_no=1, n_chunks=1)
            where = "the processor (CPU) because the GPU crashed" if prov.cpu_only else "the device Ollama chose"
            print(f"4 app extraction           OK        {time.time() - t0:6.1f}s  {len(ext.nodes)} boxes, ran on {where}")
            print("  boxes found (a good answer has Start, the 3 steps and End):")
            for n in ext.nodes:
                print(f"    - [{n.type}] {n.label}")
        except ProviderError as exc:
            print(f"4 app extraction           FAILED    {time.time() - t0:6.1f}s  {exc}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
