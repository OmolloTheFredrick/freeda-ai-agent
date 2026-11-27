# 0080: Live notices for new mail, Jira and M-PESA

- Date: 2026-11-27
- Status: accepted (R2 code ships behind `FREEDA_RECENT_UPDATES`, default off)
- Source: owner answer to the R1 design questions — "Live scope: all notices".
- Plan: `docs/RECENT_UPDATES_PLAN.md` (R2); follows decision 0079.

## Question

How do we tell the owner when something *new* arrives (mail, a Jira change, an
M-PESA SMS) without waiting for them to ask, and where does the notice appear?

## Finding

- The `notice` event already exists, but it is **turn-scoped**. The bridge only
  forwards it during a turn (`mobile_bridge.py` `FORWARDED_EVENTS`), the phone
  app only wires an `onEvent` handler for the duration of `chat()`
  (`freeda-mobile/.../gateway.ts:378`, `index.tsx:241`), and the desktop renders
  notices only inside a live-turn fold (`workspace.py:1721`). A background
  `notice` frame sent while no turn is open reaches neither surface.
- `push_event(name, data)` (`mobile_bridge.py:333`) is the bridge's broadcast to
  connected phones, from any thread. It is the right transport, but only once a
  client renders notices outside a turn — which the phone does not yet.
- The M-PESA gateway is an aiohttp app created in the bridge
  (`mobile_bridge.py` `create_app(MPESA_TOKEN)`), so a freshly ingested SMS can
  call back into the bridge without a second process or poll.
- There is precedent for a bridge background task: `_reflection_loop()`
  (`mobile_bridge.py:987`) is started at boot and retries without dying.

## Consequence

- New `recent_notices.py` reads the `recent_updates` digest, remembers what it
  has announced in `~/.freeda/recent_notices.json`, and returns a notice only
  for genuinely new items. The **first poll seeds silently**, so flipping the
  flag on never replays the backlog. A changed item (Jira status) re-notifies.
- Delivery is injected. The bridge calls it with `push_event` (phones) and
  `desktop_notify` (a macOS Notification Center banner via `osascript`). The
  banner is best-effort and can be turned off with `FREEDA_NOTIFY_DESKTOP=0`.
- Banking is **event-driven**: `mpesa_gateway.create_app(token, on_ingest=...)`
  (`mpesa_gateway.py:15`) looks up the stored row through
  `mpesa_store.notice_for_reference` (`mpesa_store.py:103`) and calls the hook
  for a new, non-duplicate transaction. The notice carries derived fields only
  (type, amount, counterparty), never the SMS body.
- Mail and Jira are **polled** by `_notices_loop` (`mobile_bridge.py:1026`)
  every `FREEDA_RECENT_NOTICES_SECONDS` (default 900, floor 60). The source set
  is `FREEDA_RECENT_NOTICES_SOURCES` (default `email,jira`). News and work stay
  pull-only: they have no stable "new event", so they remain in the digest and
  out of the banners.
- Everything is behind `FREEDA_RECENT_UPDATES`; off means no gateway hook, no
  loop, and today's behaviour is unchanged.
- **Gap, named plainly:** the phone receives the pushed `notice` frame, but the
  phone app still drops it outside a turn. Showing it there is R2.1, not
  claimed here. The desktop gets the banner today.
