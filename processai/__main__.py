"""Command line:  python -m processai FILE [FILE ...] [--engine offline|ollama] [--model NAME] [--out DIR] [--task TEXT]"""

from __future__ import annotations

import argparse
from pathlib import Path

from .heuristic import HeuristicProvider
from .pipeline import Pipeline


def main() -> None:
    ap = argparse.ArgumentParser(prog="processai", description="Generate an evidence-backed flowchart from files.")
    ap.add_argument("files", nargs="+", type=Path)
    ap.add_argument("--engine", choices=["offline", "ollama"], default="offline")
    ap.add_argument("--model", default=None)
    ap.add_argument("--task", default="")
    ap.add_argument("--mode", choices=["reconstruct", "propose"], default="reconstruct")
    ap.add_argument("--out", type=Path, default=Path("out"))
    a = ap.parse_args()
    if a.engine == "ollama":
        from .provider import RECOMMENDED_OLLAMA_MODEL, OllamaProvider
        provider = OllamaProvider(model_id=a.model or RECOMMENDED_OLLAMA_MODEL)
    else:
        provider = HeuristicProvider()
    res = Pipeline(provider).run([(f.name, f.read_bytes()) for f in a.files], task=a.task, mode=a.mode)
    for e in res.errors:
        print(f"[{e['stage']}] {e['message']}")
    for f in res.findings:
        print(f"{f['severity']:8} {f['code']}: {f['message']}")
    a.out.mkdir(parents=True, exist_ok=True)
    ext = {"report_md": "report.md", "bpmn_svg": "bpmn.svg", "bpmn_png": "bpmn.png", "bpmn_pdf": "bpmn.pdf"}
    for key, data in res.exports.items():
        path = a.out / f"process.{ext.get(key, key)}"
        path.write_bytes(data)
        print("wrote", path)


if __name__ == "__main__":
    main()
