# 0077: Keep a changelog, and treat live desktop steps as live steps

- Date: 2026-11-27
- Status: accepted
- Source: owner request — a detailed change log in `docs/` that sits beside the
  bug reports, the implementation plans and the fixes; and the owner's report
  that the orb was "starting, restarting itself" during a turn that had already
  reported a timeout.
- Phase: cross-cutting (documentation and working rules)

## Question

Where does a detailed record of what landed live, distinct from the plans (what
is ordered), the decisions (why and what was rejected) and the incidents (what
broke)? And what stops a code turn from restarting the owner's live desktop
repeatedly, or from running on top of a continuation of itself?

## Finding

- No changelog existed: `find . -maxdepth 2 -iname '*change*'` returned only
  `tests/test_mode_change.py`. The plans track phases and status in prose, the
  decisions explain one question each, and `docs/INCIDENTS.md` records failures.
  None of them answers "what shipped, in which files, with which verification"
  for a given commit, and plan status goes stale first.
- The timed-out turn did not stop when the UI showed the error. Its session
  (`ses_de5bf2…`, the desktop chat session, user row at 13:33:40) kept issuing
  tool calls at 14:57:05, 14:58:34, 14:59:44, 15:00:14 and 15:01:17, and wrote
  its final text at 15:08:19. A continuation had started at 14:37:48 in the same
  session ("carry on from where you stopped"), and a second continuation
  (`ses_de32299…`) started at 14:56:41 and ran to 15:06:53. Two runs were live on
  the same working tree from 14:56; the older one's own text at 15:03:11 reports
  "a second agent is actively working the same task", which was the newer run.
- The restarts the owner saw were the turn's own live verification, all in that
  session: seven `kill`/`pkill` + relaunch cycles of the launcher between
  14:42:47 and 14:54:34, synthetic `CGEvent` clicks posted to the real screen
  between 14:43 and 15:00, and a throwaway probe webview at 14:47:51. The new
  Freeda marker started a standalone orb by design (pid 13192, `orb.log`
  15:00:12), and the turn killed it at 15:01:17.
- No sub-agent was involved: the session used only `shell`, `read`, `edit`,
  `write` and `grep`, and `session_v2` has no child session created that day.
  No supervisor restarts the launcher either: the only Freeda launchd jobs are
  `com.freeda.adb-server` and `com.freeda.relay-tunnel`.
- **UNKNOWN:** why the run kept executing after the UI's 600 s error. The
  timestamps prove it did; no log records the termination path. The 600 s value
  is a per-request cap (`FREEDA_OPENCODE_TIMEOUT`), so the child process
  surviving the error is consistent with the evidence, but it was not observed.

## Consequence

- `docs/CHANGELOG.md` is the change ledger. One entry per landed unit, newest
  first, with status, why, what changed, flags, verification (counts and live
  evidence) and links to the decision, incident, plan and commits. An entry is
  amended only by marking it `reverted`/`superseded`, never rewritten.
- `AGENTS.md` §2: a live UI step is announced, done once, and its process is
  stopped afterwards; before a continuation, check for a live run of the same
  conversation.
- `AGENTS.md` §8: the live desktop is not a test fixture — one pass, no click or
  relaunch loop, nothing left running.
- `AGENTS.md` §11: an entry in `docs/CHANGELOG.md` is part of done.
- `docs/INCIDENTS.md` 007 records the incident with its timestamps.
- No code fix yet. Proposed, not implemented: the backend detects a live
  `opencode run` for the conversation before starting a continuation (refuse or
  queue it), and the terminal 600 s path stops the child instead of leaving it
  running.
- No flag: documentation only.

## Verification

- `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` → **885 passed** before the
  edit and **885 passed** after (no runtime file changed, so no behaviour or
  flag-off path changed).
- Evidence for the incident is the OpenCode store
  (`~/.local/share/opencode/opencode.db`: `session_message` timestamps and tool
  inputs, `session_v2.parent_id`), `~/.freeda/logs/orb.log`, and the process
  table.
- No bridge or workspace restart: neither process loads documentation, and a
  workspace restart would cut the streaming turn that wrote this. The launcher
  (`freeda.py --mini --restart`, pid 15435) was left untouched.