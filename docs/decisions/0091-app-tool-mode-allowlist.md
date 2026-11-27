# 0091: the app tool is gated by the per-mode allowlist, not only by its flag

- Date: 2026-11-28
- Status: accepted
- Source: enabling the app tool for the owner (decision 0090).

## Question
After `app_tools.AppTool` is registered behind `FREEDA_APP_TOOL`, why does it
not appear in `chat`, the mode a chat command actually runs in?

## Finding
- `agent.select_tools` first builds `ordered` (appending `AppTool()` only when
  the flag is on), then filters it by the mode's allowlist:
  `wanted = MODE_TOOL_NAMES.get(mode, MODE_TOOL_NAMES["chat"])`
  (`agent.py:293`).
- The active allowlists are loaded from `freeda_tools.json`:
  `context.reload_tool_config` does `MODE_TOOL_NAMES.clear()` then
  `MODE_TOOL_NAMES.update(modes)` (`context.py`, `reload_tool_config`). Its
  `modes.chat` list did not contain `app`, and `modes.voice` is not in the file.
- `voice` therefore falls back to `MODE_TOOL_NAMES["chat"]`, which at import is
  `DEFAULT_MODE_TOOL_NAMES["voice"] = list(DEFAULT_MODE_TOOL_NAMES["chat"])`
  (`context.py:115`).
- Result before the fix: `app` reached only the `*` modes (`work`, `terminal`);
  `chat` and `voice` left it out, even with the flag on.

## Decision
- Add `app` to `freeda_tools.json` `modes.chat`.
- Add `app` to `DEFAULT_MODE_TOOL_NAMES["chat"]` so `voice` inherits it.
- This is inert when the flag is off: the tool is not registered, so the
  allowlist entry matches nothing (flag-off behaviour unchanged).

## Consequence
- Mode matrix on 2026-11-28 with the flag on: `chat`, `voice`, `work`,
  `terminal` include `app`; `plan`, `research`, `review`, `code`, `guest`,
  `ambient` do not. With the flag off it is absent everywhere (the regression
  test covers chat/work/voice).
- The app tool itself is unchanged; the gate is the same allowlist every other
  tool goes through.
- Status: confirmed by `tests/test_app_tool.py` and a fresh-process matrix run.