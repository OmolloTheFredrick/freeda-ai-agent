# 0012: Working memory is a per-session file under the principal root

- Date: 2026-11-22
- Status: accepted
- Source: memory-tiers plan §2.2 / tiers doc §3.2

## Question
Where does working memory live, one file per session or one global, and what
happens to it on a session switch?

## Finding
Today working memory is a single `~/.pyclaw/freeda_working.md`, and it is
**rewritten on every session change**: `identity_tools.begin_session` calls
`_ensure_working_unlocked`, which rewrites the file whenever the session marker
differs. So notes do not survive a switch — W3 ("switch away and back restores
it") has no current bottom to build on. The old format is an unstructured list
of `- line` entries.

## Decision
One file per logical session at `paths.principal_root(pid)/working/<sid>.md`,
with fixed sections (Goal, Decisions, Constraints, Open items, Findings, Refs)
and one `[w_xxxx]` entry per line carrying a trailing
`<!-- pinned: ... source: ... -->` comment. Decisions and Constraints pin by
default. The parse/render/trim owner is `freeda_core/working.py`; the file is
written atomically via `paths.write_private` (0700 dir, 0600 file). Pinned
entries are never trimmed.

The legacy `freeda_working.md` is read **once** into the active session's file
(each `- line` becomes a Findings entry) and then left untouched; the path is
overridable with `FREEDA_LEGACY_WORKING` so tests never read the real
`~/.pyclaw`.

## Consequence
W3 holds: session B has an empty file, session A's notebook is intact on
return. Legacy `working_memory_add` maps to
`working_add(section='Findings', text=line)` and logs each use. M1 renders the
file into the turn and copies pinned entries + open items into the hand-over.
