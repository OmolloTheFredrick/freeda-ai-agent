# 0131: C5c session listing is blocked on the W5 unified session store

- Date: 2026-12-01
- Status: accepted
- Source: spec §22 C5; master plan W7 task 4 (C5c); W5 task 1

## Question

What does C5c require, and can it be built now?

## Finding

- **C5c is defined as a re-basing, not a new feature.** Master plan W7 task 4
  (`docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md:603-605`): "C5c session listing from
  the session model (W5): the workspace lists, adopts and resumes code sessions
  from the unified table; `code_sessions.json` remains the map to native session
  ids." The target is the **W5 unified `sessions` table** (W5 task 1,
  `docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md:493-497`), gated by `FREEDA_SESSIONS_V2`.
- **That table is not built.** The master plan status table shows W5 **open**
  (`docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md:278`) and lists the "unified session
  store + activity ledger + presence + situation" under "Not built"
  (`docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md:225`). A tree-wide `grep -rn
  FREEDA_SESSIONS_V2 --include=*.py` returns **no code hits** (the flag appears
  in docs only), and there is no `freeda_core/sessions_store.py` — only
  `freeda_core/session_model.py`.
- **`session_model.py` is the Phase 3 vocabulary, not the W5 table.** It carries
  `kind`/`visibility`/`principal`/`parent` and their filters and back-fills them
  into the two existing JSON indexes. Phase 3 is recorded done
  (`docs/IMPLEMENTATION_PLAN.md:179`).
- **The list/adopt/resume UX already exists, on the pre-W5 source.** This is why
  C5c is a source change, not new UI:
  - listing — `workspace.weave_code_conversations` (`workspace.py:6010`) reads
    `code_backend.conversations_in` (`code_backend.py:1105`), which walks the
    JSON registry `code_backend.SESSIONS` (`code_backend.py:53`,
    `~/.freeda/code_sessions.json`) and applies `session_model.is_hidden` /
    `principal_of` (`code_backend.py:1118-1120`), emitting one `conv:` row for
    the folder's newest conversation (Phase 3's one-project-session-per-folder).
  - adopt — `code_backend.adopt` (`code_backend.py:962`),
    `workspace.open_project_session` (`workspace.py:6479`) and
    `workspace.set_backend_session` (`workspace.py:6432`) link a native session
    into that registry and move the pin.
  - resume — `_continue_code` / `open_project_session` set `_open_conv`; the next
    turn resumes the native session through the registry.
- **No C5c tests exist.** `tests/` holds `test_code_native_c5.py` (C5a) and
  `test_code_native_c5b.py` (C5b) only.

## Consequence

- **C5c is planned and blocked; do not build a second session source.** The
  list/adopt/resume rebase waits for W5's unified table behind
  `FREEDA_SESSIONS_V2`. The master plan orders W5 before W7
  (`docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md:278` vs `:573`), so W5 task 1 is the
  real prerequisite.
- When C5c lands, `code_sessions.json` stays as the logical→native id map, per
  the definition, alongside the W5 table.
- Status is recorded in `docs/IMPLEMENTATION_PLAN.md` §22.37. This decision
  builds nothing.
