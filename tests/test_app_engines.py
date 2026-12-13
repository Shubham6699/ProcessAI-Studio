"""Sidebar engines: Offline rules and Local AI (Ollama, auto-detected). Everything stays on this computer."""

from pathlib import Path

import pytest

pytest.importorskip("streamlit")
from streamlit.testing.v1 import AppTest  # noqa: E402

import processai.provider as provider  # noqa: E402

APP = str(Path(__file__).resolve().parents[1] / "app.py")
OFFLINE, LOCAL = "Offline rules", "Local AI (Ollama)"


def run_app(monkeypatch, status):
    import processai
    monkeypatch.setattr(processai, "LOCAL_AI_ENABLED", True)
    monkeypatch.setattr(provider, "ollama_status", lambda *a, **k: status)
    return AppTest.from_file(APP, default_timeout=60).run()


def is_password(t) -> bool:
    return t.proto.type == t.proto.PASSWORD


def engine_radio(at):
    return next(r for r in at.sidebar.radio if r.label == "Engine")


def test_defaults_offline_without_ollama(monkeypatch):
    at = run_app(monkeypatch, {"running": False, "models": []})
    assert not at.exception
    r = engine_radio(at)
    assert r.value == OFFLINE and list(r.options) == [OFFLINE, LOCAL]


def test_defaults_local_ai_with_ollama(monkeypatch):
    at = run_app(monkeypatch, {"running": True, "models": ["llama3.2:3b", "qwen3:4b"]})
    assert engine_radio(at).value == LOCAL
    model = next(s for s in at.sidebar.selectbox if s.label == "Local model")
    assert model.value == "qwen3:4b" and list(model.options) == ["qwen3:4b", "llama3.2:3b"]


def test_ollama_running_without_models_stays_offline(monkeypatch):
    at = run_app(monkeypatch, {"running": True, "models": []})
    assert engine_radio(at).value == OFFLINE


def test_no_cloud_key_box(monkeypatch):
    at = run_app(monkeypatch, {"running": False, "models": []})
    assert not at.exception
    assert not any(is_password(t) for t in at.sidebar.text_input)
    for r in at.sidebar.radio:
        assert not any("gemini" in str(o).lower() for o in r.options)


def test_v1_is_offline_rules_only_by_default(monkeypatch):
    # v1.0.0 ships with Local AI switched off (too slow on normal laptops); the code stays for a later version.
    import processai
    monkeypatch.setattr(processai, "LOCAL_AI_ENABLED", False)
    calls = []
    monkeypatch.setattr(provider, "ollama_status", lambda *a, **k: calls.append(1) or {"running": True, "models": ["qwen3:4b"]})
    at = AppTest.from_file(APP, default_timeout=60).run()
    assert not at.exception
    assert not any(r.label == "Engine" for r in at.sidebar.radio) and calls == []
    assert any("Offline rules" in c.value for c in at.sidebar.caption)
    at.multiselect[0].select("equipment_return_sop.pdf").run()
    next(b for b in at.button if b.label == "Generate flowchart").click().run()
    assert not at.exception and "job_id" in at.session_state
    assert not any("Chat" in t.label for t in at.tabs)
