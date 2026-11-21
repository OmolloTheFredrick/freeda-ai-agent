# 0003: Segment rotation uses our own serializer, not `Session.save` (V1)

- Date: 2026-11-21
- Status: accepted
- Source: spec V1 / C2 / §12.3 / §21

## Question
Can segment rotation reuse PyClaw's `Session.save()`?

## Finding
`pyclaw/pyclaw/agent/session.py`: `class Session` exposes `save(path)`,
`load(path)`, `add_raw()` and a private `_truncate()` (trims to
`_max_messages`, default 100). `save()` writes a **single JSON object**
`{session_id, messages: [{role, content, timestamp, raw_parts}]}` (indent 2) —
not JSONL. There is no native compaction or summarizer anywhere in `pyclaw/`.

## Consequence
Segment files are written by our own journal-style serializer (matching the
version-3 transcript format so ingestion is uniform). `Session.save` is not
used for rotation, and the choice of segment extension is fixed before Phase 5
writes any rotation.
