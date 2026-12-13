"""Canonical, versioned process graph.

The graph (not an image or a Mermaid string) is the single source of truth.
Every renderer and exporter reads from these models. Evidence lives on both
nodes AND edges, and evidence status is kept separate from review status.
"""

from __future__ import annotations

from datetime import datetime, timezone
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field, field_validator

SCHEMA_VERSION = "0.4.0"


class NodeType(str, Enum):
    START = "start"
    END = "end"
    TASK = "task"
    DECISION = "decision"  # exclusive (XOR) choice
    PARALLEL_SPLIT = "parallel_split"  # AND split
    PARALLEL_JOIN = "parallel_join"  # AND join
    MERGE = "merge"  # XOR join
    SUBPROCESS = "subprocess"


class EvidenceStatus(str, Enum):
    SUPPORTED = "supported"  # quote found verbatim in a source block
    DERIVED = "derived"  # structural / inferred from explicit structure (numbering, start/end)
    PROPOSED = "proposed"  # suggested, not in sources (propose mode)
    UNKNOWN = "unknown"  # claimed evidence could not be verified
    CONFLICTING = "conflicting"  # sources disagree


class ReviewStatus(str, Enum):
    DRAFT = "draft"
    APPROVED = "approved"
    REJECTED = "rejected"
    NEEDS_CLARIFICATION = "needs_clarification"


class EdgeKind(str, Enum):
    CONTROL = "control"  # procedural sequence
    MATERIAL = "material"  # physical/material flow (not a procedure)


class SourceBlock(BaseModel):
    """A citeable unit of a source: a page, paragraph group, sheet, slide or image."""

    id: str
    source_id: str
    locator: str  # human readable anchor, e.g. "page 2", "sheet Routes rows 1-40"
    kind: str = "text"  # text | table | image | ocr (text recognized from a scan or photo)
    text: str = ""
    image_mime: Optional[str] = None
    char_count: int = 0
    layout: list[dict] = Field(default_factory=list)  # positioned text for drawings: text, x0, y0, x1, y1


class Source(BaseModel):
    id: str
    filename: str
    media_type: str
    sha256: str
    size_bytes: int
    block_ids: list[str] = Field(default_factory=list)
    warnings: list[str] = Field(default_factory=list)


class Evidence(BaseModel):
    block_id: str
    quote: str = ""
    locator: str = ""
    verified: bool = False  # set by deterministic quote check, never by the LLM


class Node(BaseModel):
    id: str
    label: str
    type: NodeType = NodeType.TASK
    lane: Optional[str] = None  # role / actor / department
    description: str = ""
    evidence: list[Evidence] = Field(default_factory=list)
    evidence_status: EvidenceStatus = EvidenceStatus.UNKNOWN

    @field_validator("label")
    @classmethod
    def _label_not_empty(cls, v: str) -> str:
        v = " ".join(v.split())
        if not v:
            raise ValueError("node label must not be empty")
        return v


class Edge(BaseModel):
    id: str
    source: str
    target: str
    condition: Optional[str] = None
    kind: EdgeKind = EdgeKind.CONTROL
    evidence: list[Evidence] = Field(default_factory=list)
    evidence_status: EvidenceStatus = EvidenceStatus.UNKNOWN


class OpenQuestion(BaseModel):
    id: str
    question: str
    related_ids: list[str] = Field(default_factory=list)


class ReviewRecord(BaseModel):
    revision: int
    decision: ReviewStatus
    reviewer: str = "anonymous"
    comment: str = ""
    at: str = Field(default_factory=lambda: datetime.now(timezone.utc).isoformat())


class ProcessGraph(BaseModel):
    schema_version: str = SCHEMA_VERSION
    title: str = "Untitled process"
    mode: str = "reconstruct"  # reconstruct | propose
    nodes: list[Node] = Field(default_factory=list)
    edges: list[Edge] = Field(default_factory=list)
    open_questions: list[OpenQuestion] = Field(default_factory=list)
    revision: int = 1
    review_status: ReviewStatus = ReviewStatus.DRAFT
    review_history: list[ReviewRecord] = Field(default_factory=list)
    provenance: dict = Field(default_factory=dict)  # model id, prompt version, provider, time

    # ---- helpers -------------------------------------------------------
    def node_map(self) -> dict[str, Node]:
        return {n.id: n for n in self.nodes}

    def outgoing(self, node_id: str) -> list[Edge]:
        return [e for e in self.edges if e.source == node_id]

    def incoming(self, node_id: str) -> list[Edge]:
        return [e for e in self.edges if e.target == node_id]
