"""Benchmark engines against hand-specified gold graphs.

    python -m benchmarks.run_benchmark                         # offline engine (no key)
    python -m benchmarks.run_benchmark --engine ollama --model qwen3:4b   # local AI (Ollama running)

Cases: the synthetic multi-domain set in benchmarks/data (27 documents, 10
processes, 6 formats) plus the app's sample files (benchmarks/gold).
Results go to benchmarks/results/<engine>.json and a Markdown table on stdout.
"""

from __future__ import annotations

import argparse
import json
import time
from collections import defaultdict
from pathlib import Path

from processai.evaluation import evaluate
from processai.heuristic import HeuristicProvider
from processai.pipeline import Pipeline

ROOT = Path(__file__).resolve().parents[1]
DATA = ROOT / "benchmarks" / "data"


def cases() -> list[dict]:
    out = []
    for item in json.loads((DATA / "index.json").read_text()):
        gold = json.loads((DATA / f"{item['process']}.gold.json").read_text())
        out.append({"path": DATA / item["file"], "gold": gold, "format": item["format"].replace("sop.", "numbered ").replace(".", " "),
                    "domain": item["domain"], "set": "multi-domain"})
    for gp in sorted((ROOT / "benchmarks" / "gold").glob("*.json")):
        gold = json.loads(gp.read_text())
        out.append({"path": ROOT / "samples" / gold["file"], "gold": gold, "format": "app sample", "domain": "samples", "set": "samples"})
    return out


def make_provider(name: str, model: str | None):
    if name == "ollama":
        from processai.provider import RECOMMENDED_OLLAMA_MODEL, OllamaProvider
        return OllamaProvider(model_id=model or RECOMMENDED_OLLAMA_MODEL)
    return HeuristicProvider()


def run(engine: str, model: str | None = None) -> dict:
    prov = make_provider(engine, model)
    rows = []
    for c in cases():
        t0 = time.perf_counter()
        res = Pipeline(prov).run([(c["path"].name, c["path"].read_bytes())])
        dt = time.perf_counter() - t0
        g = res.graph
        if g is None:
            s = {"activities": {"f1": 0.0}, "edges": {"f1": 0.0}, "decisions": {"f1": 0.0}, "evidence": {"coverage": 0.0, "precision": 0.0}}
        else:
            s = evaluate(g, c["gold"])
        fc = (res.state.get("flow_check") or {}).get("verdict", "-")
        rows.append({"file": c["path"].name, "set": c["set"], "format": c["format"], "domain": c["domain"],
                     "step_f1": s["activities"]["f1"], "edge_f1": s["edges"]["f1"], "decision_f1": s["decisions"]["f1"],
                     "evidence_coverage": s["evidence"]["coverage"], "evidence_precision": s["evidence"]["precision"],
                     "flow_check": fc, "seconds": round(dt, 2)})
    return {"engine": prov.name, "model": prov.model_id, "rows": rows}


def mean(xs):
    xs = list(xs)
    return sum(xs) / len(xs) if xs else 0.0


def summarize(result: dict) -> str:
    rows = result["rows"]
    keys = ["step_f1", "edge_f1", "decision_f1", "evidence_precision"]
    lines = [f"### {result['engine']} ({result['model']}), {len(rows)} documents", "",
             "| Group | Docs | Step F1 | Arrow F1 | Decision F1 | Evidence precision | Median s |", "|---|---|---|---|---|---|---|"]
    groups = defaultdict(list)
    for r in rows:
        groups[r["format"]].append(r)
    for name in sorted(groups):
        g = groups[name]
        secs = sorted(x["seconds"] for x in g)
        lines.append(f"| {name} | {len(g)} | " + " | ".join(f"{mean(x[k] for x in g):.2f}" for k in keys) + f" | {secs[len(secs) // 2]:.1f} |")
    secs = sorted(x["seconds"] for x in rows)
    lines.append(f"| **all** | **{len(rows)}** | " + " | ".join(f"**{mean(x[k] for x in rows):.2f}**" for k in keys)
                 + f" | **{secs[len(secs) // 2]:.1f}** |")
    return "\n".join(lines)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--engine", action="append", choices=["offline", "ollama"])
    ap.add_argument("--model", default=None)
    args = ap.parse_args()
    out_dir = ROOT / "benchmarks" / "results"
    out_dir.mkdir(exist_ok=True)
    for eng in args.engine or ["offline"]:
        res = run(eng, args.model)
        (out_dir / f"{eng}.json").write_text(json.dumps(res, indent=1))
        print(summarize(res))
        print()


if __name__ == "__main__":
    main()
