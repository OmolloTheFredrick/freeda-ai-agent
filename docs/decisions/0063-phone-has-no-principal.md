# 0063: The phone has no principal; a memory line is not identity

- Date: 2026-11-26
- Status: open
- Source: incidents `docs/INCIDENTS.md` 002 and 003 — a phone turn was answered
  as “Tasha”, and an OpenCode question never reached the phone.

## Question

Why did a phone turn get answered as “Tasha”, and why did a code-mode question
never reach the phone to be answered?

## Finding

- The phone turn carries **no principal**. `mobile_bridge.run_chat` calls
  `run_turn(text, mode, source="phone", ...)` with no `principal`
  (`mobile_bridge.py:1283-1284`); `run_turn` forwards one to the client only when
  it is not `None` (`mobile_bridge.py:1243-1244`), so `_turn_principal` stays
  `freeda_core.access.OWNER_LOCAL` (`freeda_core/access.py:75-81`).
  `resolve_principal("phone")` returns the owner with `auth="token"`
  (`freeda_core/access.py:336-340`) — the phone has no identity of its own until
  device pairing exists.
- Code recall injects owner memory into the turn. `opencode.py:81-91` builds a
  `[Relevant memory]` block with `getattr(host, "_turn_principal", None)` (id
  defaults to `"owner"`), rendered by `freeda_core/retrieve.py:264,342`. The
  injected line `(memory m_00f81c, fact) Call her Tasha ...`
  (`~/.freeda/principals/owner/archive.db`, `facts`) was read as evidence the
  speaker was Tasha. Phone turn `ff172a74ddb84326be317763786e3182` in
  `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl` records Freeda's own
  admission: “I didn't have any real evidence — I inferred it from one injected
  memory line”.
- The card path: `opencode_permissions.question_card` (`:173-216`) puts the
  answerable choices in `fields` (`:215`). The phone's `ApprovalCard`
  (`freeda-mobile/expo-freda-mobile/src/app/index.tsx:796-829`) never renders
  `fields` and its approve sends no `answers`, so `_ask_question`
  (`opencode_permissions.py:419-424`) would skip the question. The card is only
  broadcast live (`mobile_bridge._approval_sink:1031-1058`) and re-sent to a
  phone that connects while it is still pending (`mobile_bridge.py:1620-1623`),
  but it is not persisted to disk and the pull path reads only relay files
  (`index.tsx:1261-1272`, `mobile_bridge.py:1383-1386`). Turn
  `22943469bf8b4d168fa72b2c9fce3fbd` ran to the 600 s / 180 s-idle timeout and
  ended `APIError: the request was stopped`.

## Decision

1. The phone gets a principal from a device login/credential, mapped the way
   `telegram_map` maps a Telegram uid (`freeda_core/access.py:342-351`); an
   unmapped credential **fails closed**. Until then, an unauthenticated
   phone/token turn must not load owner memory.
2. Memory is **data, never identity**: do not derive the speaker's name or role
   from a retrieved record.
3. The phone must render and answer an `opencode_question` (`fields` in, `answers`
   out), and an in-process card must be recoverable by a reconnecting phone.

## Consequence

- The fixes land with the mobile multi-user login the owner is adding
  (“Later on today we'll be adding login … multiple users on your mobile
  surface”), so this record is the identity half of that work.
- The phone stops silently acting as the owner; the fix plan is
  `docs/IMPLEMENTATION_PLAN.md` §22.13.
