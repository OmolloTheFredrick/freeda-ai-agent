# 0027: A grounded, owner-only daily self-reflection

- Date: 2026-11-23
- Status: accepted
- Source: request — "save a daily summary of what I did/learned/implemented and
  what I listened to, and let me ask about a day"

## Question
How does Freeda answer "what did I do yesterday?" — in particular "what did I
listen to?" across *all* devices — without inventing it, and when is the day
written?

## Finding
Everything the answer needs already exists, so the summary can be *gathered*
rather than *guessed*:

- the turn archive holds the day's user turns and reply volume
  (`freeda_core/archive.py`; `turns_between` is a plain `[start, end)` window,
  the right shape for "everything today", not "best match for a query");
- the git log of the active project folder holds what was implemented
  (`code_backend.folder()`, read with `git log --since/--until`);
- `media_store.history(limit, since, kind)` is one **shared** store every device
  writes to, and each item keeps its `title` and `device`, so "listened to" and
  "watched" cover the phone, the desktop and the TV alike;
- `mem.created_between` holds what was learned (long-term items first written
  that day);
- archived `tool:<name>` rows are the day's activity, and the working notebook's
  Goal / Open items are what is still in progress.

Two constraints shaped the design. Reflections are private, so they are 0600
under the owner's principal and the tools refuse anyone whose role is not
`owner`. And a daily job must not depend on a model being up, so generation is
deterministic (state only) and the reference summary is stored in memory as an
`event` (the headline) plus `lesson` items (what was learned).

## Decision
- New `freeda_core/reflection.py`: EAT day bounds (`FREEDA_REFLECTION_TZ`,
  default `Africa/Nairobi`); `parse_day` for "today"/"yesterday"/a weekday/a
  date; per-day storage at
  `~/.freeda/principals/<principal>/reflections/YYYY-MM-DD.md` (0600) with a
  `.json` sidecar holding the structured data and the memory ids written;
  `build`/`render` compose the page; `run` is idempotent per day (unless
  `force`), rewriting its own memory items when re-run; `get` generates a
  missing day on demand; `due`/`maybe_run` gate the scheduled run.
- New `reflection_tools.py`: `reflection_run` (write/refresh a day) and
  `reflection_get` (read a day), both owner-only; registered in `agent.py` and
  in chat/plan in `freeda_tools.json`.
- The daily run needs no model: `mobile_bridge._reflection_loop` polls
  `reflection.maybe_run` every 15 minutes (EAT, hour `FREEDA_REFLECTION_HOUR`,
  default 21) and is cancelled with the telegram task on shutdown.
  `FREEDA_REFLECTION=0` disables it entirely.

## Consequence
The owner can say "wrap up my day" (the model calls `reflection_run`) or set the
hour and let the bridge write it. Asking "what did I do yesterday?" returns one
grounded page — done, implemented, learned, listened to, watched, activities,
in progress, open — including plays from every device. Days are EAT; a second
run for the same day does not duplicate a file or its memory items; partner and
family are refused. Tests: `tests/test_reflection.py` (10). Full suite 404
passed (was 394).
