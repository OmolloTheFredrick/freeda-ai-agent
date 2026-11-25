# 0053: The bridge restart waits for an idle turn

- Date: 2026-11-25
- Status: accepted
- Source: a live turn that was cut mid-stream by an in-place bridge restart

## Question

A mobile-bridge restart re-executes the process in place to pick up new code.
A long turn was interrupted: its reply never reached the phone, which sat on a
spinner. Why did the restart fire mid-turn, and how should it wait?

## Finding

`_restart_soon` (`mobile_bridge.py`) broadcast the restart, slept for the
requested delay, then waited for `any_turn_active()` **with a fixed 120 s cap**:

```python
deadline = time.monotonic() + 120
while any_turn_active() and time.monotonic() < deadline:
    await asyncio.sleep(0.5)
```

Any turn that ran longer than 120 s (a code turn with many tool calls easily
does) hit the cap, so the bridge closed the socket and `os.execv`'d while the
turn was still streaming. `os.execv` keeps children, so the turn's process
survived and its reply was journaled, but the closed websocket meant the surface
never rendered it live.

## Consequence

The restart waits for the turn to finish. The 120 s cap becomes a tunable
safety valve for a genuinely stuck turn, long enough that no real turn is cut.

- `_restart_soon`: loop on `any_turn_active()` with an optional deadline
  (`None` = none); log every 30 s while waiting, and log whether it proceeded
  idle or forced.
- `RESTART_MAX_WAIT` (`FREEDA_BRIDGE_RESTART_MAX_WAIT`, default 1800 s; `0` waits
  indefinitely): the safety cap.
- `tests/test_bridge_restart.py`: the wait ends when the turn goes idle, the cap
  forces, `0` waits indefinitely, and `request_restart` guards on the loop and an
  in-flight restart.

Because the running bridge is replaced in place, the new behaviour only takes
effect after the next restart — schedule that one for an idle window so the
restart that installs the fix is not itself cut.
