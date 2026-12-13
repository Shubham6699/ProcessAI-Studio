"""High-level API used by the Streamlit app, the CLI and the tests."""

from __future__ import annotations

import uuid
from dataclasses import dataclass, field
from typing import Iterator

from langgraph.types import Command

from .orchestration.graph import build_graph
from .orchestration.state import STORE
from .provider import Provider
from .schema import ProcessGraph

RECURSION_LIMIT = 80


@dataclass
class JobResult:
    job_id: str
    state: dict
    interrupted: bool = False

    @property
    def graph(self) -> ProcessGraph | None:
        g = self.state.get("graph")
        return ProcessGraph.model_validate(g) if g else None

    @property
    def findings(self) -> list[dict]:
        return self.state.get("validation_findings", [])

    @property
    def errors(self) -> list[dict]:
        return self.state.get("errors", [])

    @property
    def exports(self) -> dict[str, bytes]:
        return STORE.get(self.job_id, "exports") or {}

    @property
    def ingest(self):
        return STORE.get(self.job_id, "ingest")


@dataclass
class Pipeline:
    provider: Provider
    app: object = field(default=None)
    _jobs: list = field(default_factory=list, repr=False)

    def __post_init__(self):
        self.app = self.app or build_graph()

    def _config(self, job_id: str) -> dict:
        return {"configurable": {"thread_id": job_id, "provider": self.provider}, "recursion_limit": RECURSION_LIMIT}

    def stream(self, files: list[tuple[str, bytes]], task: str = "", mode: str = "reconstruct",
               interactive: bool = True, job_id: str | None = None) -> Iterator[tuple[str, dict]]:
        """Yield (node_name, update) pairs while the job runs. Ends at the review interrupt."""
        job_id = job_id or uuid.uuid4().hex[:12]
        for old in self._jobs:  # keep only the current job in memory
            self.forget(old)
        self._jobs = [job_id]
        STORE.put(job_id, "files", files)
        init = {"job_id": job_id, "task": task, "mode": mode, "interactive": interactive, "errors": [], "progress": []}
        yield "__job__", {"job_id": job_id}
        for chunk in self.app.stream(init, self._config(job_id), stream_mode="updates"):
            for node, update in chunk.items():
                yield node, update if isinstance(update, dict) else {}

    def forget(self, job_id: str) -> None:
        """Drop a job's checkpoints and stored files/exports from memory."""
        saver = getattr(self.app, "checkpointer", None)
        if saver is not None and hasattr(saver, "delete_thread"):
            saver.delete_thread(job_id)
        STORE.drop(job_id)

    def run(self, files, task: str = "", mode: str = "reconstruct", interactive: bool = False) -> JobResult:
        job_id = None
        for node, upd in self.stream(files, task, mode, interactive):
            if node == "__job__":
                job_id = upd["job_id"]
        return self.result(job_id)

    def result(self, job_id: str) -> JobResult:
        snap = self.app.get_state(self._config(job_id))
        return JobResult(job_id=job_id, state=dict(snap.values), interrupted=bool(snap.interrupts))

    def review(self, job_id: str, action: str, reviewer: str = "", comment: str = "", graph: dict | None = None,
               visual_confirmed: bool = False) -> JobResult:
        payload = {"action": action, "reviewer": reviewer, "comment": comment, "visual_confirmed": bool(visual_confirmed)}
        if graph is not None:
            payload["graph"] = graph
        for _ in self.app.stream(Command(resume=payload), self._config(job_id), stream_mode="updates"):
            pass
        return self.result(job_id)
