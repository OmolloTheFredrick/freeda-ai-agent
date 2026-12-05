# 0156: Hosted core H0 (`freeda_server.py`)

- Date: 2026-12-05
- Status: accepted
- Source: `docs/HOSTED_FREEDA_PLAN.md` H0; owner asked to begin with H0

## Question
How can the phone's turn loop run as a plain server — no Mac UI, no caffeinate,
no M-PESA or Telegram loops — without changing the Mac bridge or duplicating the
loop?

## Finding
The bridge is already most of a server:

- `mobile_bridge.run_turn(text, mode, source, emit, write, principal, session)`
  owns routing, the per-principal client, sessions, live-turn journal, memory,
  tools and approvals. `mobile_bridge.handle_client` owns the phone's WebSocket
  protocol (token auth, request dispatch, pending approval replay).
- `mobile_bridge.main()` adds the Mac-only work: `claim_port` + pidfile,
  `_keep_awake.start()` (caffeinate), the M-PESA API on `PORT + 1`,
  `telegram_bridge.serve()`, `_reflection_loop`, `_notices_loop`, the movie-relay
  warm-up and SIGHUP re-exec. None of that is needed to serve a turn.
- The model client is built once at module import (`client = LocalLMClient()`),
  so a hosted process gets the same client without extra wiring.
- `approvals.BROKER._fallback` denies with source `no-ui` when no sink is
  registered and stdin is not a TTY, which is exactly a headless server's case.

## Consequence
Added `freeda_server.py` with `start()`, `serve()`, `main()` and a small JSON
config (`host`, `port` only):

- Flag `FREEDA_HOSTED_CORE` (default off). With it off, `--serve` exits 2 before
  importing `mobile_bridge`; the Mac bridge path is untouched.
- It binds `websockets.serve(mobile_bridge.handle_client, host, port)` and sets
  `TOKEN`, `BRIDGE_LOOP` and `SERVER`; it does not claim a pidfile, start
  caffeinate, or start the M-PESA/Telegram/reflection/notice loops.
- Loopback is the default. A non-loopback bind needs `--allow-remote` with a
  printed reason: H1 (accounts/device tokens) and H2/H4 (TLS termination) are not
  built.
- Fail-closed on a missing bridge token, the same rule as `mobile_bridge.main()`.
- Tests `tests/test_hosted_core.py` (10): flag default/refusal/ordering, config
  validation, remote-bind and token guards, and one scripted turn over a real
  socket with one tool event and one approval card denied `no-ui`.

## Open questions / UNKNOWN
- TLS, accounts, per-device tokens and revocation are H1/H2/H4 and not built.
- Whether a hosted instance should share the phone-mode file with a Mac bridge in
  the same home is **UNKNOWN**; today it uses the same `MODE_FILE`, which is the
  intended phone-surface state.
- The bridge pidfile, launchd job and configurable phone gateway URL from the
  plan's first slice are **not** part of this change.