# 0064: Close a finished code turn instead of waiting, and never continue a done turn

- Date: 2026-11-26
- Status: accepted
- Source: incident `docs/INCIDENTS.md` 004 — a finished OpenCode turn stayed busy
  for 180 s, and a 600 s timeout auto-continued an answer that already stood.

## Question

Why does a code turn whose answer is already visible stay busy for another
three minutes, and why did one turn double itself with a `CODE_CONTINUE` retry
after the 600 s cap? Should the fix sit behind a feature flag?

## Finding

- OpenCode's own store shows the turn finished before Freeda did: each assistant
  step records `time.completed` and `finish`, and the last step of turn
  `acb6e91` completed at 17:25:00.934 with `finish=stop`, followed by an `idle`
  row at 17:25:00.937 (`~/.local/share/opencode/opencode.db`,
  `session_message`, session `ses_e8b4d0082ffeNO4a9aY7EXoo5X`). Freeda's journal
  wrote the final text and `finish` at 17:28:01.565 — 180.7 s later.
- `stream_opencode` handled only text/reasoning/tool/error events and then waited
  on `proc.stdout.readline()`; the 180 s idle watchdog (`agent.py:331`,
  `:529-532`) was the only thing that ended it. `opencode run` can leave stdout
  open because a tool subprocess can inherit the pipe.
- `OPENCODE_TIMEOUT` is 600 (`local_qwen_client.py:114`, `.env`). The outer retry
  guard called `_queue_resume` on every timeout, which always queued a
  continuation, so turn `5091abf4` (final step completed 17:44:20.621,
  `finish=stop`) hit the cap at 17:44:56 and restarted, adding a second answer at
  17:48:38.
- The 180 s figure is the idle watchdog, not speech. With audio off, the only
  speech contribution is the ~12 s busy-hold in `assistant.py:572`.

## Consequence

- `agent.py` recognises OpenCode's end-of-turn signal (`step-finish` with a
  non-tool reason, and the `session.idle`/`idle`/`session.completed`/
  `session.execution.succeeded` markers) and yields a `turn_done` event, then
  stops reading and closes the child (`agent.py:460-481`, `:667`, `:700-716`).
- The OpenCode adapter finalises on `turn_done` and sets `host._code_final`
  (`freeda_core/coding_agents/opencode.py:205`, `:293-299`).
- If the outer timeout fires after the backend has finished, `achat`/`chat`
  return the already-streamed answer instead of continuing the turn
  (`local_qwen_client.py:2792-2814`, `:3216-3221`, `:3291-3296`).
- **No new flag.** These are defect fixes with no new user-facing behaviour:
  a turn ends when the backend says it ended, and a finished turn is not
  restarted. The flag-off requirement in `AGENTS.md` §7 covers phases that ship
  behind a flag; there is no phase here. The regression tests are
  `tests/test_opencode_part_delta.py` (final-step detection, tool-call step,
  idle markers) and `tests/test_coding_agents.py` (adapter stops on `turn_done`,
  streamed-result shape).

## Open

- The exact stdout envelope that carries the marker is not captured live; the
  fix accepts several documented shapes and is inert for any it does not see
  (see incident 004, “What is UNKNOWN”).
- The ~12 s speech-tail decoupling is separate work.