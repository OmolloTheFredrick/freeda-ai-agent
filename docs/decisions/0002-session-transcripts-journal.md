# 0002: Session transcripts — text format for archive ingestion (V3)

- Date: 2026-11-21
- Status: accepted
- Source: spec V3 / §11.2 / §21

## Question
What exactly is on disk in `~/.pyclaw/sessions/*.jsonl` and
`~/.freeda/conversations/*.jsonl`, so archive ingestion parses the right shape?

## Finding
- PyClaw transcripts are a **version-3 event journal**, not flat records:
  line 1 is `{"type": "session", "version": 3, "id": ...}`, then
  `{"type": "message", "id": ..., "message": {"role", "content"}, "parentId"?: ...}`.
  The role/content live under `record["message"]`. 30 files matching
  `*.jsonl.<ts>.bak` sit beside 2 live `*.jsonl`.
- Code-mode transcripts `~/.freeda/conversations/*.jsonl` are flat:
  `{"ts", "backend", "role", "content"}`.

## Consequence
Ingestion reads `record["message"]["role"/"content"]`, skips records whose
`type` is not `message`, tolerates `parentId`, and skips `*.bak` in both
ingestion and the redaction scan. A test pins this against a real transcript
sample. Existing transcripts are never edited in place.
