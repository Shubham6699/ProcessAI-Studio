"""Chat with your documents: retrieval, cited answers, refusal when the files don't say, session-only history."""

import json
import re
from pathlib import Path

import pytest

from processai.chat import ChatAnswer, ask, retrieve
from processai.ingest import ingest_files
from processai.provider import MockProvider

DOC = ("Returns policy\n\nDamaged items are approved by the Quality Inspector before any refund.\n\n"
       + "\n\n".join(f"Unrelated paragraph {i} about parking spaces and canteen opening hours." for i in range(40))
       + "\n\nRefunds are paid by Finance within 5 working days.")


def blocks():
    return ingest_files([("policy.txt", DOC.encode())]).blocks


def reply(answer, cites, found=True):
    return json.dumps({"answer": answer, "found": found,
                       "citations": [{"block_id": b, "quote": q} for b, q in cites]})


def test_retrieve_ranks_relevant_block():
    blks = blocks()
    top = retrieve(blks, "Who approves damaged items?", k=1, whole_below=0)
    assert "Quality Inspector" in top[0].text


def test_small_documents_sent_whole():
    blks = blocks()
    assert len(retrieve(blks, "anything", k=1)) == len(blks)  # total text is small


def test_ask_keeps_valid_citations():
    blks = blocks()
    bid = next(b.id for b in blks if "Quality Inspector" in b.text)
    prov = MockProvider([reply("The Quality Inspector approves them.", [(bid, "approved by the Quality Inspector")])])
    a = ask(prov, "Who approves damaged items?", blks)
    assert isinstance(a, ChatAnswer) and a.found and len(a.citations) == 1
    assert "Who approves damaged items?" in prov.prompts[0]


def test_ask_drops_fake_quote():
    blks = blocks()
    prov = MockProvider([reply("The CEO approves them.", [(blks[0].id, "approved by the CEO personally")])])
    a = ask(prov, "Who approves damaged items?", blks)
    assert a.citations == [] and not a.found
    assert a.answer.startswith("⚠️ Unverified")


def test_not_in_docs_says_so():
    prov = MockProvider([reply("The files don't say.", [], found=False)])
    a = ask(prov, "What colour is the logo?", blocks())
    assert not a.found and "don't say" in a.answer


def test_history_and_flowchart_in_prompt():
    from processai.schema import Node, ProcessGraph
    g = ProcessGraph(title="Returns", nodes=[Node(id="n1", label="Inspect item", type="task")])
    prov = MockProvider([reply("ok", [], found=False)])
    ask(prov, "Why step 1?", blocks(), history=[("user", "hi"), ("assistant", "hello")], graph=g)
    assert "Inspect item" in prov.prompts[0] and "hello" in prov.prompts[0]


pytest.importorskip("streamlit")


def test_chat_tab_offline_explains(monkeypatch, local_ai_on):
    from streamlit.testing.v1 import AppTest

    import processai.provider as provider
    monkeypatch.setattr(provider, "ollama_status", lambda *a, **k: {"running": False, "models": []})
    monkeypatch.delenv("PROCESSAI_DEMO", raising=False)
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=120).run()
    at.multiselect[0].select("equipment_return_sop.pdf").run()
    at.button[0].click().run()
    assert not at.exception
    assert any("needs Local AI" in i.value for i in at.info)


def test_chat_end_to_end_with_local_ai(monkeypatch, local_ai_on):
    from streamlit.testing.v1 import AppTest

    import processai.provider as provider
    from tests.test_ollama import FakeOllama
    from tests.test_pipeline_llm import good_extraction

    def answer(req):
        props = req["format"].get("properties", {})
        if "answer" in props:
            return reply("Customer Service receives it.", [("S1-b1", "Receive the return request from the customer")])
        return '{"verdict": "yes", "issues": []}' if "verdict" in props else good_extraction()

    fake = FakeOllama(reply=answer)
    try:
        class LocalFake(provider.OllamaProvider):
            def __init__(self, model_id, **kw):
                super().__init__(model_id, host=fake.host)

        monkeypatch.setattr(provider, "OllamaProvider", LocalFake)
        monkeypatch.setattr(provider, "ollama_status", lambda *a, **k: {"running": True, "models": ["qwen3:4b"]})
        monkeypatch.delenv("PROCESSAI_DEMO", raising=False)
        at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=120).run()
        at.multiselect[0].select("equipment_return_sop.pdf").run()
        at.button[0].click().run()
        assert not at.exception
        at.chat_input[0].set_value("Who receives the return request?").run()
        assert not at.exception
        msgs = " ".join(m.value for m in at.markdown)
        assert "Customer Service receives it." in msgs
        assert any("Receive the return request" in c.value for c in at.caption)
    finally:
        fake.close()


def test_found_without_citations_is_unverified():
    prov = MockProvider([reply("Finance pays refunds.", [], found=True)])
    a = ask(prov, "Who pays refunds?", blocks())
    assert a.answer.startswith("⚠️ Unverified") and not a.found


def test_partly_invented_citations_are_flagged():
    blks = blocks()
    bid = next(b.id for b in blks if "Quality Inspector" in b.text)
    prov = MockProvider([reply("Inspector approves; CEO signs.",
                               [(bid, "approved by the Quality Inspector"), (bid, "the CEO signs every refund")])])
    a = ask(prov, "Who approves?", blks)
    assert len(a.citations) == 1 and "Some quotes could not be found" in a.answer


def test_new_flowchart_clears_chat_history(monkeypatch, local_ai_on):
    from streamlit.testing.v1 import AppTest

    import processai.provider as provider
    monkeypatch.setattr(provider, "ollama_status", lambda *a, **k: {"running": False, "models": []})
    at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=120).run()
    at.session_state["chat"] = [{"role": "user", "text": "old question about other files"}]
    at.multiselect[0].select("employee_onboarding.txt").run()
    at.button[0].click().run()
    assert not at.exception and at.session_state["chat"] == []


def test_app_does_not_shadow_provider_module():
    text = (Path(__file__).resolve().parents[1] / "app.py").read_text(encoding="utf-8")
    assert not re.search(r"^\s*provider\s*=", text, re.M)


def test_chat_uses_ollama_even_with_offline_rules(monkeypatch, local_ai_on):
    # Offline rules build the flowchart; if Ollama is running, chat still works through it.
    from streamlit.testing.v1 import AppTest

    import processai.provider as provider
    from tests.test_ollama import FakeOllama

    fake = FakeOllama(reply=lambda req: reply("Customer Service receives it.",
                                              [("S1-b1", "Receive the return request from the customer")]))
    try:
        class LocalFake(provider.OllamaProvider):
            def __init__(self, model_id, **kw):
                super().__init__(model_id, host=fake.host)

        monkeypatch.setattr(provider, "OllamaProvider", LocalFake)
        monkeypatch.setattr(provider, "ollama_status", lambda *a, **k: {"running": True, "models": ["qwen3:4b"]})
        monkeypatch.delenv("PROCESSAI_DEMO", raising=False)
        at = AppTest.from_file(str(Path(__file__).resolve().parents[1] / "app.py"), default_timeout=120).run()
        at.radio(key="engine").set_value("Offline rules").run()
        at.multiselect[0].select("equipment_return_sop.pdf").run()
        at.button[0].click().run()
        assert not at.exception
        assert any("qwen3:4b" in c.value for c in at.caption)
        at.chat_input[0].set_value("Who receives the return request?").run()
        assert not at.exception
        assert "Customer Service receives it." in " ".join(m.value for m in at.markdown)
        assert len(fake.requests) == 1  # the flowchart itself used the offline rules, not Ollama
    finally:
        fake.close()
