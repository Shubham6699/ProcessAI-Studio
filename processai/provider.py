"""Inference providers behind one small interface.

* OllamaProvider  - local model through Ollama on this computer (http://127.0.0.1:11434), free and private
* HeuristicProvider (see heuristic.py) - offline, rule-based, no API key needed
* MockProvider    - scripted JSON responses for tests

Everything runs on this computer: no hosted model, no API keys.
"""

from __future__ import annotations

import json
import urllib.error
import urllib.request
from abc import ABC, abstractmethod
from typing import Callable, Optional

from .compact import (
    FEW_SHOT_EXAMPLE,
    SYSTEM_PROMPT,
    AuditResult,
    Extraction,
    build_audit_prompt,
    build_extract_prompt,
    build_repair_prompt,
    parse_extraction,
)
from .schema import Node, ProcessGraph

OLLAMA_HOST = "http://127.0.0.1:11434"  # local only; never a remote host
RECOMMENDED_OLLAMA_MODEL = "qwen3:4b"  # Apache-2.0, ~2.5 GB, good at structured JSON


class ProviderError(RuntimeError):
    """Recoverable provider failure with a user-facing message."""


def inline_schema(schema: dict) -> dict:
    """Resolve local $ref/$defs so the schema works with providers that lack $ref support."""
    defs = schema.get("$defs", {})

    def walk(node):
        if isinstance(node, dict):
            if "$ref" in node:
                return walk(defs[node["$ref"].split("/")[-1]])
            return {k: walk(v) for k, v in node.items()
                    if k != "$defs" and not (k in ("title", "default") and not isinstance(v, dict))}
        if isinstance(node, list):
            return [walk(v) for v in node]
        return node

    return walk(schema)


class Provider(ABC):
    name: str = "provider"
    model_id: str = ""
    supports_vision: bool = False
    supports_repair: bool = False
    is_llm: bool = False

    @abstractmethod
    def extract(self, *, task: str, mode: str, blocks_text: str, images: list[tuple[str, bytes, str]],
                existing: list[Node], chunk_no: int, n_chunks: int, raw_blocks: list | None = None) -> Extraction:
        """Extract a partial process from one chunk of sources."""

    def repair(self, *, graph: ProcessGraph, findings: list[dict], blocks_text: str, task: str,
               images: list[tuple[str, bytes, str]]) -> Optional[Extraction]:
        return None

    def audit(self, *, graph: ProcessGraph, blocks_text: str, images: list[tuple[str, bytes, str]]) -> Optional[dict]:
        """Optional semantic check of the final flow against the sources. None = not supported."""
        return None

    def describe(self) -> dict:
        return {"provider": self.name, "model_id": self.model_id}


class LLMProvider(Provider):
    """Shared prompt/parse logic for JSON-producing chat models."""

    is_llm = True
    supports_repair = True

    audit_enabled: bool = True
    chunk_chars: int = 24_000  # characters of source text per section (one model call each)
    few_shot: bool = False  # prepend a complete worked example (helps small local models)

    @abstractmethod
    def generate_json(self, system: str, prompt: str, images: list[tuple[str, bytes, str]], schema: type = Extraction) -> str:
        """Return raw text that should contain one JSON object matching `schema`."""

    def _call(self, prompt: str, images) -> Extraction:
        last_exc: Exception | None = None
        for _attempt in range(2):  # one retry for malformed JSON
            raw = self.generate_json(SYSTEM_PROMPT, prompt, images)
            try:
                return parse_extraction(raw)
            except Exception as exc:  # pydantic / json errors
                last_exc = exc
                prompt = prompt + "\n\nYour previous answer was not valid JSON for the schema. Return JSON only."
        raise ProviderError(f"model returned invalid structured output ({last_exc.__class__.__name__})")

    def extract(self, *, task, mode, blocks_text, images, existing, chunk_no, n_chunks, raw_blocks=None):
        prompt = build_extract_prompt(task, mode, blocks_text, existing, chunk_no, n_chunks)
        if not self.few_shot:
            return self._call(prompt, images if self.supports_vision else [])
        ext = self._call(FEW_SHOT_EXAMPLE + prompt, images if self.supports_vision else [])
        copied = {n.id for n in ext.nodes if n.evidence and all(e.block_id.startswith("EX-") for e in n.evidence)}
        if copied:  # the model repeated the worked example: drop those boxes and their arrows
            ext.nodes = [n for n in ext.nodes if n.id not in copied]
            ext.edges = [e for e in ext.edges if e.source not in copied and e.target not in copied]
        return ext

    def repair(self, *, graph, findings, blocks_text, task, images):
        prompt = build_repair_prompt(graph, findings, blocks_text, task)
        return self._call(prompt, images if self.supports_vision else [])

    def audit(self, *, graph, blocks_text, images):
        if not self.audit_enabled:
            return None
        raw = self.generate_json(SYSTEM_PROMPT, build_audit_prompt(graph, blocks_text),
                                 images if self.supports_vision else [], schema=AuditResult)
        try:
            cleaned = raw.strip().strip("`").removeprefix("json").strip()
            res = AuditResult.model_validate_json(cleaned[cleaned.find("{"): cleaned.rfind("}") + 1])
        except Exception as exc:
            raise ProviderError(f"audit returned invalid output ({exc.__class__.__name__})") from exc
        return res.model_dump()


# Local traffic must never go through a system/corporate proxy: build an opener without any proxy.
_LOCAL = urllib.request.build_opener(urllib.request.ProxyHandler({}))


def _ollama_get(host: str, path: str, timeout_s: float) -> dict:
    with _LOCAL.open(f"{host}{path}", timeout=timeout_s) as resp:  # noqa: S310 (local host only)
        return json.loads(resp.read())


def ollama_status(host: str = OLLAMA_HOST, timeout_s: float = 1.0) -> dict:
    """{"running": bool, "models": [names]} for the local Ollama server. Never raises."""
    try:
        data = _ollama_get(host, "/api/tags", timeout_s)
    except Exception:
        return {"running": False, "models": []}
    return {"running": True, "models": [m.get("name", "") for m in data.get("models", []) if m.get("name")]}


def _ollama_error_text(exc: "urllib.error.HTTPError") -> str:
    """Ollama's own error message ({"error": "..."}), shortened for display."""
    try:
        raw = exc.read().decode("utf-8", errors="replace")
    except Exception:
        return ""
    try:
        text = str(json.loads(raw).get("error", raw))
    except Exception:
        text = raw
    return " ".join(text.split())[:300]


_MEMORY_HINTS = ("memory", "runner process has terminated", "allocate", "out of memory", "oom")
_GPU_HINTS = ("cuda", "ptx", "0xc0000409", "cublas", "ggml-cuda", "rocm", "hip error", "vulkan")
MIN_CTX, MAX_CTX = 4096, 16384


def context_for(system: str, prompt: str, reply_tokens: int = 2048) -> int:
    """Smallest context (multiple of 2048, 4k..16k) that fits the request. A fixed 16k context makes Ollama reserve
    gigabytes of memory even for short prompts, which fails or crawls on 8 GB laptops."""
    need = (len(system) + len(prompt)) // 3 + reply_tokens  # ~3 characters per token, conservative
    ctx = -(-need // 2048) * 2048
    return max(MIN_CTX, min(MAX_CTX, ctx))


def _is_embedding_model(name: str) -> bool:
    return "embed" in name.lower()


def pick_default_model(models: list[str]) -> str | None:
    """The recommended model if installed, else the first chat model. None if there is no usable model."""
    chat = [m for m in models if not _is_embedding_model(m)]
    if RECOMMENDED_OLLAMA_MODEL in chat:
        return RECOMMENDED_OLLAMA_MODEL
    return chat[0] if chat else None


_CPU_ONLY_MODELS: set[str] = set()  # models whose GPU run crashed in this app session


class _GpuCrash(Exception):
    def __init__(self, detail: str):
        super().__init__(detail)
        self.detail = detail


class OllamaProvider(LLMProvider):
    """Local model via Ollama's /api/chat with JSON-schema constrained output. Text stays on this computer."""

    name = "ollama"
    supports_vision = False
    chunk_chars = 10_000  # smaller sections: less memory, faster first answer on a laptop CPU
    audit_enabled = False  # the extra review call re-reads every file; too slow on a laptop
    few_shot = True

    def __init__(self, model_id: str, host: str = OLLAMA_HOST, timeout_s: int = 600, temperature: float = 0.1):
        self.model_id, self.host, self.timeout_s, self.temperature = model_id, host.rstrip("/"), timeout_s, temperature
        self.usage = {"calls": 0, "input_tokens": 0, "output_tokens": 0}
        # switched on when the graphics-card (GPU) code crashes, e.g. with an old NVIDIA driver; remembered per model
        self.cpu_only = model_id in _CPU_ONLY_MODELS

    def generate_json(self, system, prompt, images, schema=Extraction):
        while True:
            try:
                return self._generate(system, prompt, schema)
            except _GpuCrash as crash:
                if self.cpu_only:
                    raise ProviderError(
                        "Ollama's graphics-card (GPU) code crashed, even when asked to use only the processor. This "
                        "usually means the NVIDIA driver is older than Ollama needs. Fix: update the NVIDIA driver "
                        "(free, from nvidia.com or Windows Update), or make Ollama use only the processor: quit Ollama, "
                        "then in PowerShell run  setx CUDA_VISIBLE_DEVICES -1  and start Ollama again. "
                        f"Ollama said: {crash.detail}") from None
                self.cpu_only = True  # run on the processor from now on: slower, but it works
                _CPU_ONLY_MODELS.add(self.model_id)

    def _generate(self, system, prompt, schema):
        body = {
            "model": self.model_id,
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": prompt}],
            "format": inline_schema(schema.model_json_schema()),
            "stream": False,
            "options": {"temperature": self.temperature, "num_ctx": context_for(system, prompt)},
            "keep_alive": "30m",  # stay loaded between sections instead of reloading the model each time
        }
        if self.cpu_only:
            body["options"]["num_gpu"] = 0  # no layers on the graphics card
        if "qwen3" in self.model_id.lower():
            body["think"] = False  # reasoning mode is slow and not needed for extraction
        req = urllib.request.Request(f"{self.host}/api/chat", data=json.dumps(body).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
        try:
            with _LOCAL.open(req, timeout=self.timeout_s) as resp:  # noqa: S310 (local host only)
                data = json.loads(resp.read())
        except urllib.error.HTTPError as exc:
            detail = _ollama_error_text(exc)
            if exc.code == 404 or "not found" in detail:
                raise ProviderError(f"The model '{self.model_id}' is not installed in Ollama. Pick another model in the "
                                    f"sidebar, or install it with: ollama pull {self.model_id}") from exc
            if any(h in detail.lower() for h in _GPU_HINTS):
                raise _GpuCrash(detail) from exc
            if any(h in detail.lower() for h in _MEMORY_HINTS):
                raise ProviderError(
                    f"The local model '{self.model_id}' could not run: not enough free memory. Close other apps "
                    "(web browsers use a lot), then try again, or pick a smaller model such as qwen3:1.7b "
                    f"(install it with: ollama pull qwen3:1.7b). Ollama said: {detail}") from exc
            raise ProviderError(f"Ollama returned an error (HTTP {exc.code}): {detail or 'no details'}") from exc
        except (TimeoutError, OSError) as exc:
            if isinstance(exc, TimeoutError) or "timed out" in str(exc):
                raise ProviderError("The local model took too long. Try a smaller model or fewer files.") from exc
            raise ProviderError("Ollama is not running. Start Ollama (or switch to Offline rules) and try again.") from exc
        self.usage["calls"] += 1
        self.usage["input_tokens"] += int(data.get("prompt_eval_count") or 0)
        self.usage["output_tokens"] += int(data.get("eval_count") or 0)
        content = (data.get("message") or {}).get("content", "")
        if not content:
            raise ProviderError("The local model returned an empty answer.")
        return content

    def describe(self):
        return {"provider": self.name, "model_id": self.model_id, "usage": dict(self.usage)}


class MockProvider(LLMProvider):
    """Returns scripted responses. `responses` may be strings or a callable(prompt)->str."""

    name = "mock"
    model_id = "mock-1"
    supports_vision = True

    def __init__(self, responses: list[str] | Callable[[str], str], audit_responses: list[str] | None = None):
        self.responses = responses
        self.audit_responses = audit_responses
        self.audit_enabled = audit_responses is not None
        self.prompts: list[str] = []

    def generate_json(self, system, prompt, images, schema=Extraction):
        if schema is AuditResult:
            self.prompts.append(prompt)
            return self.audit_responses.pop(0)
        self.prompts.append(prompt)
        if callable(self.responses):
            return self.responses(prompt)
        if not self.responses:
            raise ProviderError("mock provider has no more responses")
        return self.responses.pop(0)
