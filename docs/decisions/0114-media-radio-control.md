# 0114: Radio control lives in the media tool, behind FREEDA_RADIO

- Date: 2026-11-28
- Status: accepted
- Source: the owner's "open/close the radio player or play a certain radio
  station or say if the radio station is not saved" request

## Question

How should the owner open and close the desktop Freeda Radio window, play a
named station, and be told when a station is not saved — given that the `media`
tool refused all radio on any non-phone surface, and the radio player had no way
to be tuned from outside its own process?

## Finding

- Radio was phone-only through `media`. `media_control_tool.py` refused every
  non-phone action except plain music/video play ("On {label} I can only play
  music or video by search; {action} isn't available here").
- The saved stations have one source of truth: `freeda-tv/radio_local.py`
  (`STREAMS`, `STATION_LABELS`, `DEFAULT_STATION`), read by
  `mobile_media.radio_stations()` / `play_radio`.
- Opening and closing a desktop app already exists generically in `apps.py`
  (`open_app`, `close_app`) plus a cross-process command mailbox
  (`send_command` / `take_command`), the pattern `jira_widget.py` uses. It is
  exposed as the `app` tool, but that is behind `FREEDA_APP_TOOL` (default off)
  and can only open the default station.
- `radio_player.py` had an internal JS `remoteControl(cmd)` for
  pause/play/next/prev but no external tune, no single-instance guard and no
  mailbox reader.
- An unsaved station today surfaces as a raw `RuntimeError("Unknown station
  'x'.")` from `mobile_media.play_radio`, with no list of what is saved.

## Consequence

- New flag `FREEDA_RADIO` (default off). With it off, the radio actions are
  absent from the tool's enum and description, the desktop refusal is unchanged,
  and the phone's unsaved-station path still raises as before.
- With the flag on, `media` gains `open_radio` / `close_radio` and, on desktop,
  `action=play kind=radio query=<station>` opens or raises the Freeda Radio
  window and tunes it. An unsaved station is reported with the saved list and is
  never played. The window verbs are desktop-only; on the phone they point at
  the desktop.
- `radio_player.py` gains a mailbox loop that reads the `radio` command once the
  page signals ready (`RadioApi.ready`) and calls `window.remoteControl('tune',
  key)` or destroys the window, so an already-open player retunes rather than
  opening a second copy.
- Tests: `tests/test_media_radio.py` (16). Verification on 2026-11-28: full
  suite **1052 → 1068 passed**.
