"""ProcessAI Studio - Streamlit UI.

Upload -> Generate flowchart -> review -> download. Run with:  streamlit run app.py
"""

from __future__ import annotations

import html
import json
import re

import streamlit as st
import streamlit.components.v1 as components

import processai
from processai import GITHUB_URL, SAMPLES_DIR, __version__, provider
from processai.exporters.bpmn_image import scene as bpmn_scene
from processai.exporters.bpmn_viewer import viewer_html
from processai.flowcheck import CHECK_ICON, VERDICT_ICON
from processai.heuristic import HeuristicProvider
from processai.ingest import LIMITS
from processai.pipeline import Pipeline
from processai.provider import ProviderError
from processai.render import banner, graphviz_available, to_dot
from processai.schema import ProcessGraph

SAMPLE_DIR = SAMPLES_DIR
BPMN_PREVIEW_MAX_NODES = 60  # bigger diagrams are offered as downloads only
NODE_LABELS = {
    "parse_sources": "Parsing files", "plan_task": "Planning sections", "extract_section": "Extracting process",
    "merge_graph": "Merging sections", "validate": "Validating graph and evidence", "repair_graph": "Self-correcting",
    "render_export": "Rendering exports", "finalize": "Rendering approved exports",
}

st.set_page_config(page_title="ProcessAI Studio", page_icon="🧭", layout="wide")


OFFLINE, LOCAL = "Offline rules", "Local AI (Ollama)"

# ---- sidebar: engine ---------------------------------------------------------
with st.sidebar:
    st.header("Engine")
    local_model, default_local = "", None
    if not processai.LOCAL_AI_ENABLED:  # v1.0.0: offline rules only
        engine = OFFLINE
        st.caption("**Offline rules**: no AI and nothing to download. Reads numbered steps, If/Otherwise branches, "
                   "route tables and diagrams. Works without internet.")
    else:
        status = provider.ollama_status(timeout_s=0.5)
        default_local = provider.pick_default_model(status["models"]) if status["running"] else None
        local_models = ([default_local] + [m for m in status["models"] if m != default_local
                                           and not provider._is_embedding_model(m)]) if default_local else []
        engine = st.radio("Engine", [OFFLINE, LOCAL], index=1 if default_local else 0, key="engine",
                          help="Offline rules: no AI, reads numbered steps, If/Otherwise branches, route tables and "
                               "diagrams. Local AI: a model running on this computer with Ollama, understands free "
                               "text. Both work without internet, and nothing leaves your computer.")
        if engine == LOCAL:
            if local_models:
                local_model = st.selectbox("Local model", local_models, index=0,
                                           help="Models installed in Ollama on this computer.")
                st.caption("🔒 Text stays on this computer. A normal laptop can take a few minutes per document.")
            elif status["running"]:
                st.warning(f"Ollama is running but has no model yet. Install one with: "
                           f"ollama pull {provider.RECOMMENDED_OLLAMA_MODEL}")
            else:
                st.warning("Ollama isn't running. Start Ollama, then reload this page. Offline rules work without it.")
    # chat always uses the local model when one is available, even when the flowchart uses offline rules
    chat_model = local_model or default_local or ""
    st.divider()
    st.caption("🔒 **Privacy:** nothing is collected. Everything runs on this computer, even without internet. "
               "Files are processed in memory and never saved, logged or sent anywhere.")
    st.caption(f"ProcessAI Studio v{__version__} · open source · [GitHub]({GITHUB_URL})")
    if not graphviz_available():
        st.error("Graphviz is not installed, so PDF/SVG/PNG export is unavailable.")


def highlight(text: str, quote: str) -> str:
    """HTML-escaped source text with the quote highlighted (whitespace/case-insensitive)."""
    words = [re.escape(w) for w in quote.split()][:60]
    safe = html.escape(text)
    if words:
        pat = re.compile(r"\s+".join(words), re.IGNORECASE)
        m = pat.search(text)
        if m:
            safe = (html.escape(text[: m.start()]) + "<mark style='background:#FDE68A'>" + html.escape(m.group(0))
                    + "</mark>" + html.escape(text[m.end():]))
    return ("<div style='white-space:pre-wrap;font-size:0.85rem;border-left:3px solid #CBD5E1;padding:0.4rem 0.8rem;"
            f"max-height:260px;overflow:auto'>{safe}</div>")


def make_provider():
    if engine == OFFLINE:
        return HeuristicProvider()
    if engine == LOCAL:
        if not local_model:
            raise ProviderError("Local AI needs Ollama with a model installed. See the sidebar, or switch to Offline rules.")
        return provider.OllamaProvider(model_id=local_model)
    raise ProviderError(f"Unknown engine: {engine}")


def make_chat_provider():
    if not chat_model:
        raise ProviderError("Chat needs Local AI. Install Ollama by double-clicking install.bat again, then reload "
                        "this page. Offline rules can build the flowchart, but they can't answer free questions.")
    return provider.OllamaProvider(model_id=chat_model)


# ---- header & inputs ---------------------------------------------------------
st.title("🧭 ProcessAI Studio")
st.markdown("Turn procedures, spreadsheets, slides, scans, blueprints and diagrams into an **evidence-backed process model**. "
            "Every step and arrow links back to a quote in your files, and gaps become open questions instead of invented steps.")

ss = st.session_state
ss.setdefault("uploader_n", 0)


def clear_all():
    """Forget files, results, chat and inputs (runs before the page is drawn again)."""
    if "pipe" in ss and "job_id" in ss:
        ss.pipe.forget(ss.job_id)
    for k in ("job_id", "pipe", "chat"):
        ss.pop(k, None)
    for k in [k for k in ss if str(k).startswith(("uploads", "samples", "task"))]:
        del ss[k]
    ss.uploader_n += 1  # new widget keys give an empty file box, sample list and task text


left, right = st.columns([3, 2])
with left:
    uploads = st.file_uploader("Upload one or more files", accept_multiple_files=True, key=f"uploads{ss.uploader_n}",
                               type=None,  # any file: unknown types are read as text or skipped with a message
                               help=f"Up to {LIMITS.files} files, {LIMITS.file_mb} MB each. Any file type: PDF, Word, Excel, PowerPoint "
                                    "(old and new), CSV, text, HTML, e-mail, images and scans. Files that can't be read "
                                    "are skipped with a message.")
with right:
    samples = sorted(p.name for p in SAMPLE_DIR.glob("*") if p.is_file())
    chosen = st.multiselect("…or try synthetic sample files", samples, key=f"samples{ss.uploader_n}",
                            placeholder="Pick samples (all fictional)")
    with st.expander("Options: task and output type"):
        task = st.text_area("What should the diagram show? (optional)", key=f"task{ss.uploader_n}",
                            placeholder="e.g. Reconstruct the return process from receipt to credit note")
        mode = st.radio("Mode", ["reconstruct", "propose"], horizontal=True,
                        format_func=lambda m: "Reconstruct documented process" if m == "reconstruct" else "Propose a process (suggestions marked)")

files = [(u.name, u.getvalue()) for u in uploads or []] + [(n, (SAMPLE_DIR / n).read_bytes()) for n in chosen]

b1, b2, _ = st.columns([2, 1, 6])
generate = b1.button("Generate flowchart", type="primary", disabled=not files)
b2.button("Clear", on_click=clear_all, help="Start over: removes your files, results and chat from memory.")

if generate:
    try:
        engine_provider = make_provider()
    except ProviderError as exc:
        st.error(str(exc))
        st.stop()
    pipe = Pipeline(engine_provider)
    ss.chat = []  # a new flowchart starts a new conversation
    job_id = None
    with st.status("Generating…", expanded=True) as status:
        try:
            for node, update in pipe.stream(files, task=task, mode=mode, interactive=True):
                if node == "__job__":
                    job_id = update["job_id"]
                elif node in NODE_LABELS:
                    msg = (update.get("progress") or [NODE_LABELS[node]])[-1]
                    status.write(f"**{NODE_LABELS[node]}** · {msg}")
            status.update(label="Done", state="complete", expanded=False)
        except Exception as exc:  # keep the UI alive and show a recoverable message
            status.update(label="Generation failed", state="error")
            st.error(f"Generation failed: {exc.__class__.__name__}: {str(exc)[:300]}")
            job_id = None
    if job_id:
        ss.pipe, ss.job_id = pipe, job_id

if "job_id" not in ss:
    st.info("Upload files or pick a sample, then click **Generate flowchart**.")
    st.stop()

pipe: Pipeline = ss.pipe
res = pipe.result(ss.job_id)
for e in res.errors:
    st.warning(f"{e['stage']}: {e['message']}")
g: ProcessGraph | None = res.graph
if g is None:
    st.error("No process graph could be produced. See the messages above.")
    st.stop()

# ---- result ------------------------------------------------------------------
status_text = banner(g)
(st.success if g.review_status.value == "approved" else st.warning)(f"**{status_text}**")

fc = res.state.get("flow_check")
if fc:
    with st.container(border=True):
        left, right = st.columns([1, 3])
        icon = VERDICT_ICON.get(fc["verdict"], "❌")
        left.markdown(f"#### Flow check\n### {icon} {fc['verdict']}")
        left.caption("Is the flow consistent with the sources?")
        right.markdown(f"**{fc['summary']}**")
        for c in fc["checks"]:
            right.markdown(f"{CHECK_ICON.get(c.get('status'), '✅' if c['passed'] else '❌')} **{c['name']}**: {c['detail']}")
        for n in fc.get("notes", []):
            right.caption(n)

errs = [f for f in res.findings if f["severity"] == "error"]
warns = [f for f in res.findings if f["severity"] == "warning"]
c1, c2, c3, c4, c5 = st.columns(5)
c1.metric("Steps & decisions", len([n for n in g.nodes if n.type.value not in ("start", "end")]))
c2.metric("Relations", len(g.edges))
supported = [x for x in [*g.nodes, *g.edges] if x.evidence_status.value in ("supported", "derived")]
c3.metric("Evidence-backed", f"{len(supported) / max(1, len(g.nodes) + len(g.edges)):.0%}")
c4.metric("Errors / warnings", f"{len(errs)} / {len(warns)}")
c5.metric("Open questions", len(g.open_questions))

visual_ids = {i for f in res.findings if f["code"] == "visual_evidence_unverified" for i in f.get("element_ids", [])}
image_ids = []
if visual_ids and res.ingest:
    _blocks = res.ingest.block_map()
    cited = [ev.block_id for el in [*g.nodes, *g.edges] if el.id in visual_ids for ev in el.evidence]
    image_ids = [b for b in dict.fromkeys(cited) if b in res.ingest.images and _blocks.get(b) and _blocks[b].kind == "image"][:4]

if g.nodes and image_ids:  # side by side so a reviewer can compare the reading with the original
    st.markdown("**Compare the reading with the source image.** Grey dashed steps and arrows were read from this image.")
    cl, cr = st.columns(2)
    with cl:
        st.graphviz_chart(to_dot(g, flow=fc), width="stretch")
    with cr:
        _files = {x["id"]: x["filename"] for x in res.state.get("source_manifest", [])}
        for b in image_ids:
            st.image(res.ingest.images[b], caption=f"Source: {_files.get(_blocks[b].source_id, '?')}, {_blocks[b].locator}",
                     width=380)
elif g.nodes:
    st.graphviz_chart(to_dot(g, flow=fc), width="stretch")
    st.caption("Solid: verified against source text, or structural. Dashed grey: read from an image or drawing (check visually). "
               "Dashed orange: evidence missing or not found. Dashed red: sources disagree. Dotted blue: proposed or assumed order.")
else:
    st.info("No process elements could be read from these files. See the open questions below.")

ex = res.exports
slug = "".join(c if c.isalnum() else "_" for c in g.title.lower())[:40] or "process"
dl = st.columns(6)
for col, (key, label, mime, ext) in zip(dl, [
    ("pdf", "PDF diagram", "application/pdf", "pdf"), ("svg", "SVG", "image/svg+xml", "svg"),
    ("png", "PNG", "image/png", "png"), ("json", "JSON graph", "application/json", "json"),
    ("bpmn", "BPMN 2.0 XML", "application/xml", "bpmn"), ("report_md", "Evidence report", "text/markdown", "md"),
]):
    if key in ex:
        col.download_button(label, ex[key], file_name=f"{slug}_rev{g.revision}_{g.review_status.value}.{ext}", mime=mime,
                            width="stretch", type="primary" if key == "pdf" else "secondary")
if "bpmn" in ex:
    big = len(g.nodes) > BPMN_PREVIEW_MAX_NODES
    with st.expander("BPMN diagram (one swimlane per role): preview and downloads", expanded=not big):
        blockers = res.state.get("bpmn_blockers", [])
        if blockers:
            st.warning("Check the BPMN before using it in another tool. Some parts are ambiguous in BPMN terms: "
                       + "; ".join(blockers[:3]) + (f" (and {len(blockers) - 3} more)" if len(blockers) > 3 else ""))
        if big:
            st.info(f"This flowchart has {len(g.nodes)} steps, too many to preview here. Download the BPMN below.")
        else:
            _w, _h, _ = bpmn_scene(g)  # size the frame to the diagram's shape so it is not mostly empty space
            vh = int(min(640, max(280, 900 * _h / max(_w, 1) + 60)))
            page = viewer_html(ex["bpmn"], height=vh)
            if hasattr(st, "iframe"):  # Streamlit >= 1.5x; components.html is deprecated
                st.iframe(page, height=vh + 10)
            else:
                components.html(page, height=vh + 10, scrolling=False)
        bd = st.columns(4)
        for col, (key, label, mime, ext) in zip(bd, [
            ("bpmn_png", "BPMN picture (PNG)", "image/png", "png"), ("bpmn_svg", "BPMN picture (SVG)", "image/svg+xml", "svg"),
            ("bpmn_pdf", "BPMN picture (PDF)", "application/pdf", "pdf"), ("bpmn", "BPMN model (.bpmn XML)", "application/xml", "bpmn"),
        ]):
            if key in ex:
                col.download_button(label, ex[key], file_name=f"{slug}_bpmn_rev{g.revision}_{g.review_status.value}.{ext}",
                                    mime=mime, width="stretch", key=f"dl_{key}")
        st.caption("Pictures (PNG, SVG, PDF) are for reading, printing and slides. The .bpmn file is the editable model: "
                   "the same diagram as BPMN 2.0 XML, which opens visually in [demo.bpmn.io](https://demo.bpmn.io), "
                   "Camunda Modeler, Signavio or Bizagi. Drag to move the diagram and use + / − to zoom.")

# ---- human approval -------------------------------------------------------------
with st.container(border=True):
    st.subheader("Human approval")
    if res.interrupted:
        st.write("A person must approve before exports are stamped **APPROVED**. Approval is never automatic, "
                 "and any edit to the graph resets it to draft.")
        a1, a2 = st.columns([1, 2])
        who = a1.text_input("Reviewer name", max_chars=80)
        need_reason = bool(fc and fc["verdict"] == "NO")
        comment = a2.text_input("Comment" + (" (required: the flow check says NO)" if need_reason else " (optional)"), max_chars=500)
        need_visual = bool(fc and fc["verdict"] == "NEEDS VISUAL CHECK")
        seen = st.checkbox("I compared the chart with the source image and the steps and arrows match.",
                           disabled=not need_visual, value=False) if need_visual else False
        b1, b2, _ = st.columns([1, 1, 2])
        can_approve = bool(who.strip()) and not errs and (comment.strip() or not need_reason) and (seen or not need_visual)
        if b1.button("✅ Approve", type="primary", disabled=not can_approve, width="stretch",
                     help="Needs a reviewer name and no validation errors. If the flow check says NO, explain why in the comment. "
                          "If it needs a visual check, tick the box after comparing with the source image."):
            pipe.review(ss.job_id, "approve", reviewer=who, comment=comment, visual_confirmed=bool(seen))
            st.rerun()
        if b2.button("✏️ Request changes", disabled=not who.strip(), width="stretch",
                     help="Records your comment and keeps the model as a draft. Edit it in the 'Edit graph' tab."):
            pipe.review(ss.job_id, "request_changes", reviewer=who, comment=comment)
            st.rerun()
    else:
        st.write(f"Review closed: **{status_text}**")
    for r in g.review_history:
        st.caption(f"Revision {r.revision}: {r.decision.value.replace('_', ' ')} by {r.reviewer} at {r.at[:19].replace('T', ' ')} UTC. {r.comment}")

tab_names = ["Inspect a step", "Open questions", "Evidence table", "Validation", "Sources & coverage", "Edit graph"]
if processai.LOCAL_AI_ENABLED:
    tab_names.append("💬 Chat with your documents")
tabs = st.tabs(tab_names)
tab_inspect, tab_q, tab_ev, tab_val, tab_src, tab_edit = tabs[:6]

with tab_inspect:
    nm = g.node_map()
    ing = res.ingest
    blocks = ing.block_map() if ing else {}
    files_by_id = {s["id"]: s["filename"] for s in res.state.get("source_manifest", [])}
    options = [("node", n.id) for n in g.nodes] + [("edge", e.id) for e in g.edges]

    def fmt(o):
        if o[0] == "node":
            n = nm[o[1]]
            return f"{n.type.value}: {n.label}"
        e = next(x for x in g.edges if x.id == o[1])
        lbl = lambda i: nm[i].label if i in nm else i  # noqa: E731
        return f"arrow: {lbl(e.source)} → {lbl(e.target)}" + (f" [{e.condition}]" if e.condition else "")

    choice = st.selectbox("Pick a step or arrow to see where it comes from", options, format_func=fmt) if options else None
    if choice:
        el = nm[choice[1]] if choice[0] == "node" else next(x for x in g.edges if x.id == choice[1])
        st.markdown(f"Evidence status: **{el.evidence_status.value}**" + (f" · Lane: **{el.lane}**" if getattr(el, "lane", None) else ""))
        if not el.evidence:
            st.info("No quote is attached. Structural elements (start, end, sequence between verified steps) are derived; "
                    "anything else should be checked by the reviewer.")
        for ev in el.evidence:
            blk = blocks.get(ev.block_id)
            src = files_by_id.get(blk.source_id, "?") if blk else "?"
            st.markdown(f"{'✅ verified quote' if ev.verified else '⚠️ not verified'} · **{src}**, {ev.locator or ev.block_id}")
            if blk and blk.kind == "image" and ing and blk.id in ing.images:
                st.image(ing.images[blk.id], caption=f"Read from image: “{ev.quote}”", width=520)
            elif blk:
                st.markdown(highlight(blk.text, ev.quote), unsafe_allow_html=True)

with tab_q:
    if g.open_questions:
        for q in g.open_questions:
            st.markdown(f"- {q.question}")
    else:
        st.write("No open questions.")

with tab_ev:
    nm = g.node_map()
    rows = [{"element": f"{n.type.value}: {n.label}", "status": n.evidence_status.value, "lane": n.lane or "",
             "evidence": " | ".join(f"{'✔' if e.verified else '✖'} {e.block_id} ({e.locator}): {e.quote}" for e in n.evidence)}
            for n in g.nodes]
    rows += [{"element": f"edge: {nm[e.source].label if e.source in nm else e.source} → {nm[e.target].label if e.target in nm else e.target}"
              + (f" [{e.condition}]" if e.condition else ""), "status": e.evidence_status.value, "lane": "",
              "evidence": " | ".join(f"{'✔' if v.verified else '✖'} {v.block_id}: {v.quote}" for v in e.evidence)}
             for e in g.edges]
    st.dataframe(rows, width="stretch", hide_index=True)

with tab_val:
    if not res.findings:
        st.success("No findings.")
    for f in res.findings:
        {"error": st.error, "warning": st.warning}.get(f["severity"], st.info)(f"`{f['code']}` {f['message']}")
    st.caption("Passing validation means the graph is well formed and quotes exist in the sources. It does not prove the process is correct.")

with tab_src:
    for s in res.state.get("source_manifest", []):
        st.markdown(f"**{s['id']} · {s['filename']}** ({s['media_type']}, {s['size_bytes']:,} bytes, {len(s['block_ids'])} blocks)")
        for w in s["warnings"]:
            st.caption(f"⚠ {w}")
    cov = res.state.get("coverage")
    if cov:
        st.write(f"Blocks cited with a verified quote: **{cov['cited_ratio']:.0%}**")
        st.dataframe(cov["blocks"], width="stretch", hide_index=True)
    ing = res.ingest
    if ing:
        with st.expander("Extracted source text"):
            for b in ing.blocks:
                st.markdown(f"**{b.id}** · {b.locator} · {b.kind}")
                if b.kind == "image" and b.id in ing.images:
                    st.image(ing.images[b.id], width=420)
                else:
                    st.code(b.text[:3000], language=None)

with tab_edit:
    if res.interrupted:
        st.write("Edit the canonical JSON (labels, edges, conditions, evidence). Saving creates a new revision, "
                 "re-runs validation and resets approval.")
        txt = st.text_area("Graph JSON", json.dumps(g.model_dump(mode="json"), indent=2, ensure_ascii=False), height=420)
        if st.button("Save edit and re-validate"):
            try:
                edited = json.loads(txt)
                ProcessGraph.model_validate(edited)
            except Exception as exc:
                st.error(f"Invalid graph JSON: {str(exc)[:400]}")
            else:
                pipe.review(ss.job_id, "edit", reviewer="editor", graph=edited)
                st.rerun()
    else:
        st.write("This job is closed. Generate again to edit.")


# ---- chat with your documents (local model through Ollama; history only in this browser session) ----------
if processai.LOCAL_AI_ENABLED:
    with tabs[6]:
        if not chat_model:
            st.info("Chat needs Local AI (Ollama) on this computer. Install it by double-clicking install.bat again and "
                    "answer Y when it asks about the local AI model, then reload this page. Offline rules can build the "
                    "flowchart, but they can't answer free questions.")
        elif not res.ingest:
            st.info("Generate a flowchart first, then ask questions about the same files here.")
        else:
            st.caption(f"Chat uses the local model **{chat_model}** on this computer. Answers come only from your "
                       "files and quote them. History is kept only while this tab is open.")
            chat = ss.setdefault("chat", [])
            for turn in chat:
                with st.chat_message(turn["role"]):
                    st.markdown(turn["text"])
                    for c in turn.get("cites", []):
                        st.caption(f"“{c['quote']}” · {c['where']}")
            question = st.chat_input("Ask about your documents, e.g. Who approves a damaged return?")
            if question:
                from processai.chat import ask

                history = [(t["role"], t["text"]) for t in chat if not t["text"].startswith("⚠️")]
                chat.append({"role": "user", "text": question})
                try:
                    with st.spinner("Thinking…"):
                        ans = ask(make_chat_provider(), question, res.ingest.blocks, history=history, graph=g)
                    bmap = res.ingest.block_map()
                    files = {s["id"]: s["filename"] for s in res.state.get("source_manifest", [])}
                    cites = [{"quote": c.quote, "where": f"{files.get(bmap[c.block_id].source_id, '')}, "
                                                          f"{bmap[c.block_id].locator}"} for c in ans.citations]
                    chat.append({"role": "assistant", "text": ans.answer, "cites": cites})
                except ProviderError as exc:
                    chat.append({"role": "assistant", "text": f"⚠️ {exc}"})
                st.rerun()
            if chat and st.button("Clear chat"):
                ss.chat = []
                st.rerun()
