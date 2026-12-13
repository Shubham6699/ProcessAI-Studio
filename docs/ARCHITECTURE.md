# Architecture notes (v1.0)

## Principles

1. **The canonical graph is the product.** Diagrams, BPMN, JSON and reports are all generated from one `ProcessGraph`.
2. **Deterministic first, AI where needed.** Parsing, chunking, merging, quote checks, validation, layout and export are plain code. The engine is called only to interpret sources (`extract_section`) and, for AI engines, to fix validation errors (`repair_graph`), both bounded. In v1.0 the engine is the offline rules engine; the Local AI engine (Ollama) is built but switched off until v2.0.
3. **No silent completion.** Anything the sources don't support is either marked (`unknown`, `proposed`) or turned into an open question.
4. **Humans approve, machines don't.** The review gate is an interrupt. Edits create a new revision and reset approval.

## Pipeline state

`processai/orchestration/state.py` defines `ProcessJobState`. It contains:

| Field | Meaning |
|---|---|
| `job_id`, `task`, `mode`, `interactive` | job inputs (`mode`: reconstruct / propose) |
| `source_manifest`, `ingest_warnings` | per-file hash, size, block ids, warnings (skipped pages, unsupported content) |
| `chunks`, `chunk_index` | planned sections and their status: `pending`, `processed`, `unresolved: …`, `excluded: …` |
| `partial_graphs` | one graph per processed section |
| `graph` | the merged canonical graph (dict) |
| `validation_findings`, `coverage`, `bpmn_blockers` | deterministic check results |
| `repair_attempts` | bounded self-repair counter (max 2) |
| `errors`, `progress` | recoverable errors and a human-readable trace |

Raw bytes, page images and export files live in `JobStore`, a bounded in-process LRU store, so checkpoints stay small.

## Evidence status vs review status

| Evidence status | Set when |
|---|---|
| `supported` | at least one cited quote was found (after normalization) in the cited text block |
| `derived` | structural element (start/end/merge/join), or a sequence edge between two supported elements |
| `proposed` | no evidence, in *propose* mode |
| `unknown` | evidence missing or not found, or only visual (image) evidence that needs human inspection |
| `conflicting` | reserved for sources that disagree |

Review status (`draft`, `approved`, `rejected`, `needs_clarification`) is separate and is only changed by a person.

## Validation checks

Errors: empty graph, duplicate ids, dangling edges, missing start or end, end with outgoing edges, nodes not reachable from start, nodes with no path to an end, citations of unknown blocks.
Warnings: multiple starts, start with incoming edges, decision with fewer than 2 branches or with unlabeled branches, parallel split/join arity, implicit branching from a plain activity, self loops, quotes not found, missing evidence.
Info: visual evidence awaiting human check, open questions.

These checks confirm the graph is well formed and that its quotes exist. They do not prove the process is correct or sound.

## Multi-document and large inputs

Blocks are grouped into chunks of about 24k characters and at most 4 images, in document order, and no block is ever dropped. Each chunk is extracted in sequence. The model sees the nodes already extracted, so it can link across sections by reusing ids. The same activity seen again in a later chunk is merged deterministically (same type, label similarity ≥ 0.9, at most two words and no numbers different); steps of one chunk are never merged with each other. Chunks over the deployment budget (12) are marked `excluded` and reported, never silently skipped.

## Limits (configurable in code)

| Limit | Value |
|---|---|
| Files per job | 8 |
| Size per file / total | 10 MiB / 25 MiB |
| PDF pages read | 60 |
| Images per job | 12 |
| Sections per job | 12 |
| Repair attempts | 2 |
| LangGraph recursion limit | 80 |
| Nodes rendered | 400 |
| Generations per browser session | 15 |

## Final flow check (v0.5)

`processai/flowcheck.py` produces a YES / NO / NEEDS VISUAL CHECK verdict (the last when the only gaps are image-read steps or arrows; a reviewer's confirmed approval turns it into YES) after every validation and is embedded in the PDF banner, the evidence report and the app. YES requires all of:

1. at least one step was extracted;
2. well-formed structure (start, end, no dangling or duplicate ids);
3. every step lies on a path from start to an end;
4. every branch point is an explicit decision with labelled branches (no ambiguous branching);
5. steps and arrows are `supported` or `derived` (nothing unverified, read only from an image, or merely assumed);
6. no `conflicting` sources;
7. with an AI engine: the one-call semantic audit (`audit_semantics`) answers "yes".

YES means *consistent with the sources by these checks*, not that the real-world process is correct.

## Review states

`draft` → (`needs_clarification` via *Request changes*) → `approved` or `rejected`. Approval needs a reviewer name and no validation errors, and needs a written reason when the flow check says NO. Editing the graph creates a new revision and resets it to `draft`. Every decision is stored in `review_history` with the reviewer, a UTC timestamp and the flow verdict at that moment.

## Multi-document cross-check (offline engine)

The richest document becomes the main model. Every other document that has explicit structure is compared with it:
- Matching steps get an extra citation.
- A pair of steps in the opposite order (by BFS depth from start) marks both steps `conflicting` and adds an open question.
- Steps that exist only in the other document are listed.
