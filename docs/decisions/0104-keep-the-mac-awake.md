# 0104: Keep the Mac awake for the bridge and the Expo dev server

- Date: 2026-11-28
- Status: accepted
- Source: owner request — the phone must reach the bridge, and Metro must stay
  reachable, while the Mac sits idle

## Question

How do the mobile bridge and the Expo dev server keep macOS from sleeping
without keeping the display lit, and how does that survive the bridge's in-place
restart?

## Finding

- The bridge restarts itself with `os.execv` (`mobile_bridge._exec_self`), which
  keeps the PID; the pidfile deliberately stays in place across the restart
  (`mobile_bridge._exec_self` docstring). A watcher that names the PID therefore
  survives the restart.
- The bridge has several launch paths (`python mobile_bridge.py`, the CLI, an
  agent inside a phone turn), so wrapping one command in `caffeinate` would miss
  the others. An in-process call covers every path.
- `caffeinate -i -m -s -w <pid>` prevents idle system sleep, disk sleep and (on
  AC) system sleep. Omitting `-d` leaves the display free to sleep, which is what
  the owner asked for.
- The Expo app's scripts started `expo start` directly (`package.json`), and
  Metro is what the phone reconnects through, so it needs the same treatment.
- The app's own screen is a separate machine; this record does not add
  `expo-keep-awake` (the owner declined it).

## Consequence

- `freeda_core/keep_awake.py` starts or reuses `caffeinate -ims -w <pid>` on
  Darwin, records the watcher in `~/.freeda/keep_awake.<pid>.pid`, and verifies a
  recorded PID still runs `caffeinate` watching that PID before reusing it. It is
  a no-op off macOS and with `FREEDA_KEEP_AWAKE=0`; a missing `caffeinate` is not
  fatal.
- `mobile_bridge.main` calls `keep_awake.start()` after `_write_pidfile()` and
  logs the watcher PID.
- `freeda-mobile/expo-freda-mobile/scripts/start-awake.js` starts Expo under
  `caffeinate -ims` on macOS; `start`, `android`, `ios` and `web` point at it.
  Off macOS it runs `npx expo start` unchanged.
- The prefix is `-ims`, not `-dims`: the display may sleep.
- Tests: `tests/test_keep_awake.py` (7) cover the Darwin flags, opt-out, re-exec
  reuse, a recycled PID, a missing binary and stop.