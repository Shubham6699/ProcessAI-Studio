"""Shared test switches."""

import pytest


@pytest.fixture
def local_ai_on(monkeypatch):
    """Local AI is switched off in v1.0.0; tests of that (kept) code path switch it on."""
    import processai
    monkeypatch.setattr(processai, "LOCAL_AI_ENABLED", True)
