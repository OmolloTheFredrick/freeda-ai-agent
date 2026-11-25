# 0045: The phone badges a live turn running in another chat

- Date: 2026-11-25
- Status: accepted
- Source: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` Phase 3.3 ("show a 'live in
  another chat' badge instead of adopting a foreign turn"); follows decision 0044

## Question

After decision 0044 the phone reads only its own session's journal, so a turn
running in another chat is no longer adopted — but nothing tells the reader it is
running at all. How should the phone learn that a turn is live elsewhere, given
the session-scoped read and the phone's lack of idle polling?

## Finding

- The phone's `chat.live` read is now session-scoped (`mobile_bridge._live_session`
  → `live_turn.session_for(phone_mode(), client)`), so it can never surface another
  chat's turn.
- The per-principal document **is** the cross-session view: `begin` always writes
  it and sets `session` when given one (`live_turn.py:357-358,365-366`), so it holds
  the newest `begin` across every conversation, with its session. `snapshot()`
  (session-less) reads it (`live_turn.py:476-487`).
- The phone only polls while it already watches an active turn
  (`index.tsx` interval keyed on `liveRecovery?.status`); while idle it reads the
  live turn on connect, on `AppState` resume, and on jump-to-latest. So the badge
  only needs to be computed on those reads — no extra polling.
- `LiveTurnSnapshot.session` already exists on both the folded journal
  (`_fold_journal`, `live_turn.py:143`) and the legacy document, so a session
  comparison is available server-side without the phone knowing its own key.

## Consequence

- New `live_turn.elsewhere(principal, session)`: the newest active turn whose
  `session` differs from `session` (idle when it is this session's, finished, or
  session-less). The per-principal document is the source, so it is the cross-session
  view, not a second journal.
- The bridge folds it into the `chat.live` reply as `elsewhere` (one round trip; the
  phone already calls `chat.live` on connect/resume/refresh), and
  `LiveTurnSnapshot.elsewhere?` carries it.
- The phone sets `liveElsewhere` from `elsewhereLive(snapshot)` on those reads and
  renders a calm pill ("Live in another chat", top-left) instead of adopting a
  foreign turn. It is informational: switching to that chat would need a
  session→chat mapping the phone does not have, so the pill does not navigate.
- Residual: the badge is only as fresh as the last connect/resume/refresh read; a
  turn that starts in another chat while the phone idles on a chat will not badge
  until the next such read. Adding idle polling was deliberately not done (it would
  cost requests without changing the adopt behaviour, which is already session-safe).
