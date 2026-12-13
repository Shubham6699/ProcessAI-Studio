"""Write BPMN exports of all sample files to a folder (used by CI to validate them with bpmn-moddle)."""

import sys
from pathlib import Path

from processai.heuristic import HeuristicProvider
from processai.pipeline import Pipeline

out = Path(sys.argv[1] if len(sys.argv) > 1 else "out/bpmn")
out.mkdir(parents=True, exist_ok=True)
for f in sorted((Path(__file__).resolve().parents[1] / "samples").iterdir()):
    res = Pipeline(HeuristicProvider()).run([(f.name, f.read_bytes())])
    if "bpmn" in res.exports:
        (out / f"{f.stem}.bpmn").write_bytes(res.exports["bpmn"])
        print("exported", f.stem)
