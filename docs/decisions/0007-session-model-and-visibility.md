# 0007: Session model, back-fill and workspace visibility (Phase 3)

- Date: 2026-11-22
- Status: accepted
- Source: spec v3 §10 / plan §4.2 / decision 0004

## Question
Every session gets `kind`, `visibility`, `principal`, `parent`, `project`,
`segments`, `active_segment`, `summary` and `compactions`. Where do they live,
how is the existing data back-filled, and how is "one chat per principal" done
without renaming the opaque keys?

## Decision
- **One module owns the model.** `freeda_core/session_model.py` defines the
  vocabulary (`chat` | `project` | `internal`, `workspace` | `hidden`), the
  per-entry defaults and back-fill (`ensure_entry`), the internal-run classifier
  (file-name markers: sub-agent, cron, widget/news/title, compaction, terminal),
  the principal→session sidecar, and the visibility filters.
- **Both indexes are extended.** `freeda_sessions.py` back-fills `sessions.json`
  on load; `code_backend.py` back-fills `code_sessions.json` on load. Back-fill
  *creates* an entry for any transcript that lacks one (a transcript only gets an
  index entry when a title is set, so a fresh home has none), then fills the
  missing fields. **A transcript is never rewritten** — only the index is.
- **One chat per principal is a listing rule, not a visibility rewrite.** The
  canonical chat is bound in `session_principals.json`
  (`{"owner": {"chat": "<id>"}}`), chosen in priority order: the transcript the
  desktop currently shares (`shared_chat.json`, so the row follows the session in
  use), then the existing binding, then the newest chat. `list_sessions` keeps
  only the canonical chat row among the non-hidden ones. The other chats keep
  `visibility = workspace` in the index: they are simply not listed. This matters
  because forcing every non-canonical chat to `hidden` would promote an
  explicitly hidden (private) chat the next time the index is reconciled.
- **Project sessions.** Each `c-*` registry entry becomes `kind = project`,
  `project = <folder>`, `segments = [<log>.jsonl]`, `visibility = workspace`.
  `code_backend.conversations_in` drops hidden and foreign-principal
  conversations, and `weave_code_conversations` lists one project session per
  folder (the newest).
- **Filter at the shared chokepoints.** Both `workspace.py` (`list_sessions`,
  `list_project_sessions`) and `mobile_bridge.py` (`list_chats`,
  `project_sessions`) call these two paths, so the filter lives in one place
  rather than being duplicated per surface.
- **Deferred to Phase 4/5.** Stitching a chat across rotated segments and
  compaction records (`compactions`, `active_segment` swapping) is Phase 5, so
  `open_session` still opens the active segment. Hidden sessions stay on disk and
  stay indexed, which is what Phase 4's archive recalls.

## Consequence
Back-fill is idempotent and safe on the owner's live data: a dry run against the
real `~/.freeda/sessions.json` (on a temp copy) added all fields, left the
transcripts untouched, and showed one Chat row — the `freeda-openrouter.jsonl`
transcript named in `shared_chat.json`. Adding hidden-`kind` or non-owner
sessions is now just a field, and `list_sessions(include_hidden=True)` keeps them
reachable for tests and a future "show hidden" affordance.
