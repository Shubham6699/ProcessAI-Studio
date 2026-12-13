"""Typed LangGraph state and the side store for large artifacts.

Checkpointed state carries only small, serializable data (manifests, the
canonical graph as a dict, findings). Raw uploads, images and export bytes
live in `JobStore`, keyed by job id, so checkpoints never duplicate them.
"""

from __future__ import annotations

import threading
import time
from collections import OrderedDict
from typing import Any, TypedDict


class ProcessJobState(TypedDict, total=False):
    job_id: str
    task: str
    mode: str  # reconstruct | propose
    interactive: bool
    source_manifest: list[dict]
    ingest_warnings: list[str]
    chunks: list[dict]  # {"id", "block_ids", "image_block_ids", "status"}
    chunk_index: int
    partial_graphs: list[dict]
    graph: dict  # canonical ProcessGraph.model_dump()
    validation_findings: list[dict]
    coverage: dict
    repair_attempts: int
    review_status: str
    exports: list[str]
    bpmn_blockers: list[str]
    semantic_audit: dict | None
    flow_check: dict
    provider: dict
    errors: list[dict]
    progress: list[str]


class JobStore:
    """In-process, bounded store for per-job binary artifacts (thread-safe LRU with expiry).

    Jobs not touched for `ttl_s` seconds are dropped automatically, so uploads never linger in memory.
    """

    def __init__(self, max_jobs: int = 8, ttl_s: float = 1800):  # small: public hosts have ~1 GB RAM
        self._data: OrderedDict[str, dict[str, Any]] = OrderedDict()
        self._touched: dict[str, float] = {}
        self._lock = threading.Lock()
        self.max_jobs = max_jobs
        self.ttl_s = ttl_s

    def _purge_locked(self, now: float) -> int:
        old = [j for j, t in self._touched.items() if now - t > self.ttl_s]
        for j in old:
            self._data.pop(j, None)
            self._touched.pop(j, None)
        return len(old)

    def purge_expired(self, now: float | None = None) -> int:
        with self._lock:
            return self._purge_locked(time.time() if now is None else now)

    def put(self, job_id: str, key: str, value: Any) -> None:
        with self._lock:
            now = time.time()
            self._purge_locked(now)
            self._data.setdefault(job_id, {})[key] = value
            self._data.move_to_end(job_id)
            self._touched[job_id] = now
            while len(self._data) > self.max_jobs:
                gone, _ = self._data.popitem(last=False)
                self._touched.pop(gone, None)

    def get(self, job_id: str, key: str, default: Any = None) -> Any:
        with self._lock:
            now = time.time()
            self._purge_locked(now)
            if job_id in self._data:
                self._touched[job_id] = now
            return self._data.get(job_id, {}).get(key, default)

    def drop(self, job_id: str) -> None:
        with self._lock:
            self._data.pop(job_id, None)
            self._touched.pop(job_id, None)


STORE = JobStore()
