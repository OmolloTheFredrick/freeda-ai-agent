# 0167: Career agent CA3 — the daily run and the briefing

- Date: 2026-12-07
- Status: accepted
- Source: `docs/CAREER_AGENT_PLAN.md` CA3; owner said "Proceed with CA3"

## Question
How should the daily career job run unattended, be idempotent, spend model quota
only when the route is healthy, and give the owner a briefing without ever asking
for approval from the background?

## Finding / choices
- **Sync runner, thread-dispatched.** `daily.run` does its network and model work
  in worker threads (`asyncio.run` inside `_search_blocking`/`_score_blocking`),
  exactly as `reflection.maybe_run` is called. Both callers use
  `asyncio.to_thread`: the bridge's `_career_loop` and the `career_briefing`
  tool's `run_now`. This keeps the async bridge loop free and avoids nesting loops.
- **Idempotent per local day.** `due()` is false before `FREEDA_CAREER_HOUR`
  (default 6, tz from `FREEDA_CAREER_TZ` else `FREEDA_REFLECTION_TZ`) and false
  once the day's briefing exists; `maybe_run` returns `None` for both.
- **Jobs propose; they do not ask.** The run never constructs an approval
  request. The test monkeypatches `approvals.BROKER.request` to fail if it is
  ever called.
- **A missing profile is still a briefing.** No CV or no searchable titles writes
  a one-line setup briefing and announces "0 new matches", rather than silence.
- **A cooling route is a note, not a spend.** `score.route_ready()` gates the
  scoring loop; when no candidate is available the briefing records
  `scoring skipped: <detail>` and scores nothing.
- **One notice.** `daily.run` calls the notifier once with
  `briefing.headline(...)`. The default notifier is
  `recent_notices.emit([notice])` (workspace banners); `_career_loop` passes a
  notifier that also pushes to phones via `mobile_bridge.push_event`, so the
  notice reaches every surface that already receives notices.
- **Briefing files.** `career/briefings/YYYY-MM-DD.md` (what a person reads) plus
  a `.json` sidecar (what the tool and the UI read), both 0600.
- **Tool surface.** `career_briefing` (`get`, `run_now`) joins `career_jobs` in
  `chat`; it is classed as a side-effect tool because `run_now` writes, which also
  keeps it out of `research`/`review`. `career_profile` still stays out of `chat`.
- **Loop.** `mobile_bridge._career_loop` mirrors `_reflection_loop` (25 s startup
  delay, 900 s poll, failures logged and retried, cancelled on shutdown) and runs
  only when `FREEDA_CAREER` is on.

## Consequence
- New: `freeda_core/career/briefing.py`, `freeda_core/career/daily.py`, the
  `career_briefing` tool in `career_tools.py`, and `_career_loop` in
  `mobile_bridge.py`.
- Changed: `agent.py` (registers the tool behind the flag), `context.py` and
  `freeda_tools.json` (`career_briefing` in chat), `freeda_core/policy.py`
  (side-effect class).
- Tests: `tests/test_career_daily.py` (8) — before the hour nothing; one briefing
  and one notice per day with a second call a no-op; the setup briefing; a cooling
  route records the skip; dismissed jobs are not resurrected by a later day; the
  tool builds and reads; the flag gate.

## Open questions / UNKNOWN
- The run's live behaviour against real Exa output is not exercised (no network
  in tests); the parser is the tolerant one from CA2.
- `career_briefing` currently returns markdown text; CA6 decides the workspace and
  phone shape.
- The briefing's "top N" is every scorer-passing job, not a fixed count; if the
  shortlist floods, a cap belongs in CA4/CA6.