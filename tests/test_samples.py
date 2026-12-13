"""Every bundled sample produces a usable flowchart in offline mode."""

import pytest

from processai import SAMPLES_DIR
from processai.diagram import ocr_available
from processai.heuristic import HeuristicProvider
from processai.pipeline import Pipeline

SAMPLES = sorted(p.name for p in SAMPLES_DIR.iterdir() if p.is_file())
IMAGE_LIKE = {".png", ".jpg"}


def test_samples_folder_has_all_formats():
    exts = {p.rsplit(".", 1)[-1] for p in SAMPLES}
    assert {"pdf", "csv", "docx", "txt", "png", "doc"} <= exts


@pytest.mark.parametrize("name", SAMPLES)
def test_each_sample_produces_flowchart(name):
    if (name.endswith(".png") or "scanned" in name) and not ocr_available():
        pytest.skip("needs OCR")
    r = Pipeline(HeuristicProvider()).run([(name, (SAMPLES_DIR / name).read_bytes())])
    g = r.graph
    assert g is not None
    tasks = [n for n in g.nodes if n.type.value in ("task", "decision")]
    assert len(tasks) >= 3, [n.label for n in g.nodes]
    assert not [f for f in r.findings if f.get("severity") == "error"], r.findings
    if not any(name.endswith(e) for e in IMAGE_LIKE) and "scanned" not in name and "blueprint" not in name:
        evs = [ev for n in g.nodes for ev in n.evidence]
        assert evs and sum(ev.verified for ev in evs) / len(evs) >= 0.8


def test_benchmark_supports_ollama_engine():
    from benchmarks.run_benchmark import make_provider
    from processai.provider import OllamaProvider
    p = make_provider("ollama", "llama3.2:3b")
    assert isinstance(p, OllamaProvider) and p.model_id == "llama3.2:3b"
    assert make_provider("ollama", None).model_id == "qwen3:4b"
