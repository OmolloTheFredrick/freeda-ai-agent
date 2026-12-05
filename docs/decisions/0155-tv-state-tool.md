# 0155: TV power/wake/use check (`tv_state`)

- Date: 2026-12-05
- Status: accepted
- Source: owner asked whether the TV is on, awake and being actively used

## Question
Can Freeda tell from a chat turn whether the TV is powered on, awake and in
active use — without a person looking at the panel?

## Finding
The TV is an Android box reachable over adb, so one shell round trip answers it
(measured 0.57 s without the playback sample, 2.7 s with it; live probe
2026-12-05):

- `dumpsys power` → `mWakefulness`, `Display Power: state`, `mLastWakeTime`,
  `mLastUserActivityTime` (the only thing Android counts as "user activity").
- `dumpsys display` → `mScreenState`, `mBrightnessState`.
- `dumpsys window` `mCurrentFocus` → foreground package/activity (a Dream/screensaver
  activity means the TV is on but not in use).
- `dumpsys media_session` → `active`, `state`, `position`, `speed`.

Two limits were measured, not assumed:

1. A media session can say `state=3` (playing) while the position never moves.
   On the live set YouTube reported playing at 1:07 for 16 minutes with a static
   position, and a 3 s resample confirmed it. `state` alone would have claimed
   the TV was in use; the position delta shows it is stuck. Positions are in
   milliseconds, so the check compares a ≥500 ms delta.
2. adb sees the box, never the panel's backlight or which HDMI input the panel
   is showing. "Off" therefore means "no adb device answered" and is reported as
   `off_or_unreachable`, never as proof the panel is dark.

## Consequence
Added `tv_state()` / `parse_state()` / `state_text()` to
`freeda-cli/freeda_cli_tv.py`, `freeda tv state [--json]`, and the read-only
`media(action="tv_state")` action, which reuses the same code and needs no new
grant.

- One adb round trip: the probe script is a single `adb shell` invocation, then
  an in-shell `sleep 2` resamples the media session to detect a stuck player.
- Verdicts: `on_and_in_use`, `on_and_stalled`, `on_idle`, `on_screensaver`,
  `on_unknown_activity`, `asleep`, `off_or_unreachable`, `unknown`. Idle means no
  remote input for 5 minutes and no advancing media.
- The parser is pure (`parse_state`), so tests feed canned `dumpsys` transcripts
  and never touch adb (`tests/test_tv_state.py`).
- `media` is already classed as a side-effect tool in `freeda_core/policy.py`, so
  `tv_state` inherits that class and stays out of read-only modes. No policy
  change was needed.
- Flag-off path unchanged: no existing action, mode or tool registration was
  removed or altered; `tv_state` is an added enum value.

## Open questions / UNKNOWN
- HDMI-CEC exposes a vendor-specific `mPowerStatus` (`2` on this set) that is not
  documented per-vendor; it is not used for the verdict.
- Whether the box can be watched by another person while the panel shows a
  different input is **UNKNOWN**; the tool reports the box's own state.