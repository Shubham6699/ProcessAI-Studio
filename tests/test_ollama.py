"""Local AI through Ollama: detection, request shape and the full pipeline against a fake local server."""

import json
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

import pytest

from processai.pipeline import Pipeline
from processai.provider import (
    RECOMMENDED_OLLAMA_MODEL,
    OllamaProvider,
    ProviderError,
    ollama_status,
    pick_default_model,
)
from tests.test_pipeline_llm import FILES, good_extraction


class FakeOllama:
    def __init__(self, models=("qwen3:4b",), reply=None):
        self.models, self.reply, self.requests = list(models), reply, []
        outer = self

        class H(BaseHTTPRequestHandler):
            def log_message(self, *a):
                pass

            def _send(self, code, obj):
                body = json.dumps(obj).encode()
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)

            def do_GET(self):
                if self.path == "/api/tags":
                    self._send(200, {"models": [{"name": m} for m in outer.models]})
                else:
                    self._send(404, {"error": "not found"})

            def do_POST(self):
                req = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.requests.append(req)
                if req["model"] not in outer.models:
                    return self._send(404, {"error": f"model '{req['model']}' not found"})
                props = req["format"].get("properties", {})
                content = outer.reply(req) if outer.reply else (
                    '{"verdict": "yes", "issues": []}' if "verdict" in props else good_extraction())
                self._send(200, {"message": {"role": "assistant", "content": content}, "done": True})

        self.server = ThreadingHTTPServer(("127.0.0.1", 0), H)
        self.host = f"http://127.0.0.1:{self.server.server_port}"
        threading.Thread(target=self.server.serve_forever, daemon=True).start()

    def close(self):
        self.server.shutdown()


@pytest.fixture
def fake():
    f = FakeOllama()
    yield f
    f.close()


def test_status_not_running():
    st = ollama_status(host="http://127.0.0.1:9", timeout_s=0.5)
    assert st == {"running": False, "models": []}


def test_status_lists_models(fake):
    assert ollama_status(host=fake.host) == {"running": True, "models": ["qwen3:4b"]}


def test_zero_models():
    f = FakeOllama(models=())
    try:
        st = ollama_status(host=f.host)
        assert st["running"] and st["models"] == [] and pick_default_model(st["models"]) is None
    finally:
        f.close()


def test_pick_default():
    assert pick_default_model(["llama3.2:3b", RECOMMENDED_OLLAMA_MODEL]) == RECOMMENDED_OLLAMA_MODEL
    assert pick_default_model(["llama3.2:3b", "mistral:7b"]) == "llama3.2:3b"


def test_embedding_only_models_ignored():
    assert pick_default_model(["nomic-embed-text:latest", "mxbai-embed-large"]) is None
    assert pick_default_model(["nomic-embed-text:latest", "gemma3:4b"]) == "gemma3:4b"


def test_generate_json_request_shape(fake):
    prov = OllamaProvider(model_id="qwen3:4b", host=fake.host)
    prov.generate_json("system text", "prompt text", [])
    req = fake.requests[0]
    assert req["model"] == "qwen3:4b" and req["stream"] is False
    assert req["format"]["type"] == "object" and "$ref" not in json.dumps(req["format"])
    assert req["messages"][0] == {"role": "system", "content": "system text"}
    assert req["options"]["temperature"] == pytest.approx(0.1)


def test_default_host_is_local_only():
    assert OllamaProvider(model_id="x").host == "http://127.0.0.1:11434"


def test_pipeline_with_fake_ollama(fake):
    r = Pipeline(OllamaProvider(model_id="qwen3:4b", host=fake.host)).run(FILES)
    assert r.graph and len(r.graph.nodes) == 7
    assert r.graph.provenance["provider"] == "ollama"


def test_invalid_json_twice_raises_provider_error():
    f = FakeOllama(reply=lambda req: "not json at all")
    try:
        with pytest.raises(ProviderError):
            OllamaProvider(model_id="qwen3:4b", host=f.host).extract(
                task="", mode="reconstruct", blocks_text="x", images=[], existing=[], chunk_no=1, n_chunks=1)
    finally:
        f.close()


def test_missing_model_message(fake):
    with pytest.raises(ProviderError, match="not installed in Ollama"):
        OllamaProvider(model_id="nope:1b", host=fake.host).generate_json("s", "p", [])


def test_not_running_message():
    with pytest.raises(ProviderError, match="Ollama is not running"):
        OllamaProvider(model_id="qwen3:4b", host="http://127.0.0.1:9", timeout_s=1).generate_json("s", "p", [])


def test_ollama_ignores_system_proxy(fake, monkeypatch):
    # A corporate proxy must never see local Ollama traffic (and must not break it).
    monkeypatch.setenv("http_proxy", "http://127.0.0.1:9")
    monkeypatch.setenv("HTTP_PROXY", "http://127.0.0.1:9")
    monkeypatch.setenv("no_proxy", "")
    monkeypatch.setenv("NO_PROXY", "")
    import urllib.request
    monkeypatch.setattr(urllib.request, "_opener", None)  # urlopen caches its opener; force a fresh one
    assert ollama_status(host=fake.host)["running"]
    OllamaProvider(model_id="qwen3:4b", host=fake.host).generate_json("s", "p", [])


def test_server_error_text_is_shown():
    # Ollama answers failures as {"error": "..."}; the user must see that text, not only "HTTP 500".
    f = FakeOllama()
    msg = "failed to parse JSON schema grammar"
    import json as _json
    handler = f.server.RequestHandlerClass

    def do_post(self):
        body = _json.dumps({"error": msg}).encode()
        self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    handler.do_POST = do_post
    try:
        with pytest.raises(ProviderError) as exc:
            OllamaProvider(model_id="qwen3:4b", host=f.host).generate_json("s", "p", [])
        assert "HTTP 500" in str(exc.value) and msg in str(exc.value)
    finally:
        f.close()


def test_ollama_check_script_reports_each_step(fake, capsys):
    import importlib.util
    from pathlib import Path
    spec = importlib.util.spec_from_file_location("ollama_check", Path(__file__).resolve().parents[1] / "scripts" / "ollama_check.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    assert mod.main(["--host", fake.host]) == 0
    out = capsys.readouterr().out
    assert "=== qwen3:4b ===" in out and "1 graphics card (GPU)" in out and "2 processor only (CPU)" in out
    assert "3 CPU + JSON schema" in out and "4 app extraction" in out and "[task] Receive invoice" in out


# ---- speed and memory on small laptops (8 GB RAM) ----------------------------------------------

def test_context_is_sized_to_the_prompt(fake):
    # A fixed 16k context reserves gigabytes of memory even for a tiny prompt. Size it to the request.
    prov = OllamaProvider(model_id="qwen3:4b", host=fake.host)
    prov.generate_json("s", "short prompt", [])
    prov.generate_json("s", "word " * 6000, [])  # ~30k characters
    small, big = (r["options"]["num_ctx"] for r in fake.requests)
    assert small == 4096
    assert small < big <= 16384


def test_model_stays_loaded_between_sections(fake):
    OllamaProvider(model_id="qwen3:4b", host=fake.host).generate_json("s", "p", [])
    assert fake.requests[0]["keep_alive"] == "30m"


def test_local_ai_uses_smaller_sections_and_no_extra_audit(fake):
    from processai.provider import LLMProvider
    prov = OllamaProvider(model_id="qwen3:4b", host=fake.host)
    assert prov.chunk_chars < LLMProvider.chunk_chars
    long_text = "\n".join(f"{i}. Step number {i} is done by the clerk and checked carefully before moving on." for i in range(1, 300))
    Pipeline(prov).run([("long_procedure.txt", long_text.encode())])
    extract_calls = [r for r in fake.requests if "verdict" not in r["format"].get("properties", {})]
    audit_calls = [r for r in fake.requests if "verdict" in r["format"].get("properties", {})]
    assert len(extract_calls) >= 2 and audit_calls == []


def _failing_ollama(msg):
    f = FakeOllama()
    handler = f.server.RequestHandlerClass

    def do_post(self):
        self.rfile.read(int(self.headers["Content-Length"]))
        body = json.dumps({"error": msg}).encode()
        self.send_response(500)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    handler.do_POST = do_post
    return f


@pytest.mark.parametrize("msg", ["model requires more system memory (5.6 GiB) than is available (3.1 GiB)",
                                 "llama runner process has terminated: exit status 2",
                                 "unable to allocate CPU buffer"])
def test_out_of_memory_gets_a_plain_explanation(msg):
    f = _failing_ollama(msg)
    try:
        with pytest.raises(ProviderError) as exc:
            OllamaProvider(model_id="qwen3:4b", host=f.host).generate_json("s", "p", [])
        text = str(exc.value)
        assert "not enough free memory" in text and "close other apps" in text.lower() and msg in text
    finally:
        f.close()


GPU_CRASH = ("llama-server process has terminated: exit status 0xc0000409: CUDA error: the provided PTX was compiled "
             "with an unsupported toolchain.")


@pytest.fixture(autouse=True)
def _fresh_cpu_memory():
    import processai.provider as p
    p._CPU_ONLY_MODELS.clear()
    yield
    p._CPU_ONLY_MODELS.clear()


def test_gpu_driver_crash_retries_on_cpu_and_stays_there():
    # An old NVIDIA driver makes Ollama's GPU code crash. The model still works on the processor (num_gpu 0).
    f = FakeOllama()
    handler = f.server.RequestHandlerClass
    orig = handler.do_POST

    def do_post(self):
        n = int(self.headers["Content-Length"])
        body = self.rfile.read(n)
        req = json.loads(body)
        if req.get("options", {}).get("num_gpu") != 0:
            f.requests.append(req)
            data = json.dumps({"error": GPU_CRASH}).encode()
            self.send_response(500)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)
            return
        import io
        self.rfile = io.BytesIO(body)
        orig(self)

    handler.do_POST = do_post
    try:
        prov = OllamaProvider(model_id="qwen3:4b", host=f.host)
        prov.generate_json("s", "p", [])
        prov.generate_json("s", "p2", [])
        gpu_tries = [r for r in f.requests if r.get("options", {}).get("num_gpu") != 0]
        cpu_runs = [r for r in f.requests if r.get("options", {}).get("num_gpu") == 0]
        assert len(gpu_tries) == 1 and len(cpu_runs) == 2  # second call goes straight to CPU
        OllamaProvider(model_id="qwen3:4b", host=f.host).generate_json("s", "p3", [])  # e.g. the next chat question
        assert len([r for r in f.requests if r.get("options", {}).get("num_gpu") != 0]) == 1
    finally:
        f.close()


def test_gpu_crash_on_cpu_too_explains_the_driver_fix():
    f = _failing_ollama(GPU_CRASH)
    try:
        with pytest.raises(ProviderError) as exc:
            OllamaProvider(model_id="qwen3:4b", host=f.host).generate_json("s", "p", [])
        text = str(exc.value)
        assert "graphics" in text and "NVIDIA driver" in text and "CUDA_VISIBLE_DEVICES" in text
    finally:
        f.close()


def test_local_ai_prompt_shows_a_complete_example(fake):
    # Small local models stop after one box unless they see what a complete answer looks like.
    from processai.compact import FEW_SHOT_EXAMPLE, parse_extraction
    ex = parse_extraction(FEW_SHOT_EXAMPLE.split("EXAMPLE OUTPUT:", 1)[1].split("END OF EXAMPLE", 1)[0])
    assert len(ex.nodes) >= 6 and any(n.type == "decision" for n in ex.nodes) and len(ex.edges) >= 6
    OllamaProvider(model_id="qwen3:4b", host=fake.host).extract(
        task="", mode="reconstruct", blocks_text="[S1-b1]\n1. Do A.\n2. Do B.", images=[], existing=[], chunk_no=1, n_chunks=1)
    prompt = fake.requests[0]["messages"][1]["content"]
    assert "EXAMPLE OUTPUT:" in prompt and prompt.index("END OF EXAMPLE") < prompt.index("1. Do A.")
    assert "Every numbered step" in prompt


def test_copied_example_steps_are_dropped():
    from tests.test_pipeline_llm import good_extraction
    d = json.loads(good_extraction())
    d["nodes"].insert(1, {"id": "x1", "label": "Log the order", "type": "task", "evidence": [{"block_id": "EX-b1", "quote": "The clerk logs the order"}]})
    d["edges"].append({"source": "x1", "target": "n1"})
    f = FakeOllama(reply=lambda req: json.dumps(d))
    try:
        ext = OllamaProvider(model_id="qwen3:4b", host=f.host).extract(
            task="", mode="reconstruct", blocks_text="[S1-b1]\nx", images=[], existing=[], chunk_no=1, n_chunks=1)
        assert "x1" not in {n.id for n in ext.nodes} and all("x1" not in (e.source, e.target) for e in ext.edges)
    finally:
        f.close()
