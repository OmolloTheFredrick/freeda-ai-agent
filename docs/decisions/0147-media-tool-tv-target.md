# 0147: The `media` tool can target the Freeda TV with `device=tv`

- Date: 2026-12-05
- Status: confirmed
- Source: owner request — "does the media tool have these standalone player tv
  options as well?", then "Proceed".

## Question

The `freeda` CLI can already push radio/music/video to the Freeda TV
(`freeda tv …`, and a trailing `tv` on the standalone players). Should the chat
`media` tool reach the TV too, and how?

## Finding

- The `media` tool (`media_control_tool.MediaControlTool`) targeted only the
  surface the user was talking from (`surface.active()`), so from chat there was
  no way to play on the TV.
- The TV behaviour already exists and is reusable: `freeda_cli_tv.play_target`
  (`freeda-cli/freeda_cli_tv.py:469`), `play_radio` (`:498`), `stop` (`:385`).
  Nothing in the tool layer imported them.
- The lazy "add `freeda-cli` to `sys.path` then import" pattern already exists
  at `brains._usage_probe_module` (`brains.py:1630`).

## Consequence

- The tool gains an optional `device` parameter (`enum ["here","tv"]`, default
  `here`). Only `play` and `stop`/`off`/`close` use it; read actions ignore it.
  With `device=tv` the tool calls the CLI TV controls and returns one line
  (the CLI's stdout is captured). No new flag, so the default path is unchanged
  and the flag-off regression is the existing behaviour.
- Rejected alternatives: widening the pyclaw `browser` tool (exposed
  `evaluate`, unrelated); a new dedicated TV tool (a second registry entry and
  mode list for a two-value option); auto-routing based on words in `query`
  (hidden behaviour the model cannot reason about).
- Files: `media_control_tool.py`, `tests/test_media_control_tv.py`; registry
  entry in `docs/TOOLS.md`.
- Live TV playback from chat is **UNKNOWN** until exercised on a real TV; the
  unit tests fake `freeda_cli_tv`.
