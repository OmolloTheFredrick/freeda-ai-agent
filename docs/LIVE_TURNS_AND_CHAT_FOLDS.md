# Live turns, folds, and cross-surface continuity

Date: 2026-11-23
Status: plan — Phase 0 shipped, Phases 1–5 open
Basis: first-hand reading of `live_turn.py`, `assistant.py`, `mobile_bridge.py`,
`workspace.py`, `reasoning_store.py`, and the phone's `src/app/index.tsx` at
`d31c019`. File:line evidence is attached to each claim.

Scope: make a chat turn observable from any surface, live while it runs and
coherent as history afterwards, and render every turn as one simple foldable
row (Claude-style). Mobile is the proof of concept; the workspace follows.

---

## 0. Verdict

The goal is right, and most of the plumbing already exists — `live_turn.py`
keeps a turn on disk so a reconnecting surface can adopt it, and both the
phone and the workspace already poll it. Two assumptions in the request are
wrong, though, and they are the reason it feels unreliable:

1. **There is not "one live turn per session" — there is one per principal.**
   Every new turn overwrites the previous snapshot. A turn running in session
   A disappears from view the moment session B starts, and opening session B
   can never show session A's live work.
2. **Workspace code-mode turns are not published at all.** The snapshot is
   written by `assistant.ask` (orb / desktop chat) and
   `mobile_bridge.run_turn` (phone, Telegram). The workspace's code stream is
   driven from the page against the OpenCode server and never calls
   `live_turn.begin` — so the mode most used on the desktop is the one the
   phone cannot see.

There is also an actual bug behind "Could not refresh live turn: not
connected" — it is a stale client, not a connectivity problem — fixed on
mobile in this change (§2.4).

Everything else (fold UI, avatar, trailing whitespace, orb icon/show-hide/fan)
folds in below as Phases 3–5 without changing the direction.

---

## 1. What is already true

| Capability | Evidence | State |
|---|---|---|
| A turn is persisted outside the UI | `live_turn.py:98` `begin()`, `:123` `event()`, `:157` `finish()`, `:190` `snapshot()` | done |
| Survives socket drops, readable by any surface | `~/.freeda/live_turn.json`, atomic write `live_turn.py:83` | done |
| Per-principal isolation (owner vs Telegram family) | `_path()` `live_turn.py:47`, `principal_key` | done |
| Approval ownership handover | `claim()` `live_turn.py:215`; `live_turn_claim` in `workspace.py:6726`, `mobile_bridge.py:1248` | done |
| Phone recovers on connect | `index.tsx` connect `.then` → `c.liveTurn()` | done |
| Phone polls a running turn | `index.tsx:660` (1.5 s while `status === 'active'`) | done |
| Desktop recovers a turn | `workspace.py:1774` `refreshLiveTurn`, `:1743` `pollAdoptedLive` | done |
| Reasoning survives a turn | `reasoning_store.py:25` `append`, `:40` `load` | done |
| Fold for *recovered* turns | `workspace.py:1624` `paintAdoptedProgress`; `index.tsx` `TurnProgress` | done |
| Fold for *every* turn | — | **missing** |

So "persistent across devices" is half-built: the record persists, but it is
last-writer-wins, per principal, and only for some turns.

---

## 2. Corrections, with evidence

### 2.1 One slot per principal, not per session

`begin()` writes a fresh document to one path and replaces it
(`live_turn.py:104-115`). The file has no `session` or `conversation` field.
Consequence: the snapshot is *the latest turn for that person*, whichever
chat it belongs to. The workspace's "Refresh live turn"
(`workspace.py:1774`) and the phone's adopt path
(`index.tsx` `liveRecovery`) therefore cannot attach a turn to the session it
belongs to; they can only append it to whatever is on screen.

**Correction:** key the record by session. `parent`/session id must be part of
the record and the file name (see §3.1).

### 2.2 Workspace code mode does not publish

`live_turn` is imported in exactly three places: `mobile_bridge.py` (`:1095`,
`:1106`), `assistant.py` (`:263`), and tests. It is not called anywhere in
`workspace.py`; the only `live_turn` token there is the `live_turn_snapshot`
RPC name (`workspace.py:1748`). Code-mode turns run through the workspace's
own `/api` proxies to the OpenCode server, so no snapshot is written.

**Correction:** the workspace's server-side code path publishes to the same
journal as everything else (§3.3, Phase 2). This is the single change that
makes the feature true for the mode you actually use.

### 2.3 "As soon as connected" is a poll of the newest snapshot, not a replay

Both clients do this:

- phone: on connect, one `chat.live`; while active, `setInterval` 1.5 s
  (`index.tsx:660`);
- workspace: adopt once, then `ADOPTED_POLL_MS = 1500`
  (`workspace.py:1599`, `:1743`).

`live_turn.event` coalesces deltas into a 0.35 s flush and keeps only the
current text/reasoning/events (`live_turn.py:133-152`), so a surface that
reconnects mid-turn sees the *latest* state, not the missed events. That is
enough to "show what is happening" but not to make history coherent: there is
nothing to resume *from*, and no way to know whether a gap was skipped.

**Correction:** add a monotonic `seq` to the record and expose
`live_turn.since(seq)`; clients resume from their last seq instead of
re-reading the whole snapshot (§3.3).

### 2.4 The "not connected" notice is a stale client — fixed

Path, exactly:

1. `handleSend` captures the `gateway` instance in its closure.
2. If the socket drops mid-turn, the app receives `offline`, sets
   `reconnectTick` (`index.tsx:553-563`), tears down the client and builds a
   new `GatewayClient` (`index.tsx:531,621`).
3. The turn's `finally` still calls `refreshLiveTurn()` (`index.tsx:909`)
   against the **old** instance, whose `ws` is now `null`. `request()`
   rejects `new Error('not connected')` (`gateway.ts:405`).
4. The catch wrote that message into `micNotice`
   (`index.tsx` before this change), and `micNotice` was never cleared, so it
   stayed under the composer while the header — driven by the new client —
   said "Connected".

Fixed in this change:

- `gatewayRef` always points at the live client; `refreshLiveTurn()` defaults
  to it.
- Transport failures (`not connected`, `connection lost/closed`, `timed out`)
  from a refresh are treated as "no live turn right now", not as an error.
- The notice is cleared when a new socket becomes ready.

Residual risk: `micNotice` is still a shared sink for microphone, attachment,
mode and chat errors. Phase 3.4 splits it into a mic notice and a transient
status line with a timeout.

### 2.5 Smaller: `assistant.ask` drops the principal

`assistant.ask` resolves `principal` (`assistant.py:267`) but calls
`live_turn.begin(t, source, mode_name)` without passing it
(`assistant.py:270`). `mobile_bridge.run_turn` passes it correctly
(`:1107`). Today `assistant.ask` serves owner-local surfaces, so it is latent,
but it is a cross-principal leak waiting for a second surface. Pass the
resolved principal.

---

## 3. Target architecture

### 3.1 One journal per session

New on-disk shape, written by every surface:

```
~/.freeda/live/<principal>/<session>.jsonl
```

- one line per mutation: `{seq, at, turn, type, ...}`;
- first line per turn: `{type:"turn", id, prompt, source, origin, owner,
  mode, status:"active", started_at}`;
- then `{type:"text"|"reasoning"|"tool_start"|"tool_end"|"route"|
  "notice"|"brain_switch"|"error", data}`;
- last: `{type:"finish", status, reply, error, finished_at}`.

`live_turn.snapshot(session)` folds the journal to the same dict shape the
clients already consume, so `LiveTurnSnapshot` does not change. `seq` is
global per journal, so a client can ask for `since: n`.

Keep `~/.freeda/live_turn.json` as a compatibility read for one release:
`snapshot()` with no session returns the newest across journals. When it
ages out, delete it.

### 3.2 Turn lifecycle

```
begin(session, prompt, source, mode, principal) -> turn_id
event(turn_id, kind, payload)   # appends, assigns seq
finish(turn_id, status, reply, error)
snapshot(session|principal)     # folded view
since(session, seq)             # deltas for a reconnecting client
claim(turn_id, surface)         # unchanged semantics
```

Concurrency stays as today: one running turn per principal
(`mobile_bridge._turn_lock`, `assistant`'s `s.b`). "Async" means one person
can leave and come back, not that one person runs two model turns at once.
Per-session journals make *different* sessions independent on the read side.

### 3.3 Publish from every producer

Three producers, one API:

| Producer | Where | Change |
|---|---|---|
| Phone / Telegram | `mobile_bridge.run_turn` `:1107` | pass `session` (the phone's active conversation) |
| Orb / desktop chat | `assistant.ask` `:270` | pass `session` + the resolved `principal` |
| Workspace code mode | `workspace.py` `/api` stream | **new**: wrap the OpenCode stream in `live_turn.begin/event/finish` with the OpenCode session id |
| Workspace non-code | `assistant.ask` via the orb path | already covered |

The workspace is a pywebview app, so the wrapper lives in its Python `Api`
class next to `live_turn_snapshot` (`workspace.py:6716`), not in page JS.

### 3.4 Subscribe, don't poll

Bridge already owns a websocket (`mobile_bridge`). Add
`chat.live.subscribe {session, since}` and push
`{name:"live", data:{turn, seq, events}}` frames. Keep the 1.5 s poll as a
fallback for the workspace's pywebview channel for one release.

### 3.5 The fold is a view of the journal

The fold is not a second data source. It renders exactly the folded turn:
count + duration + reasoning + event blocks. History replay uses the same
journal (linked by `session`), so a completed turn and its fold come from one
record. `reasoning_store` becomes redundant for new turns but stays for old
ones until backfilled.

---

## 4. The fold UX (Claude-style)

You liked Claude's shape; this is the mapping.

Claude:

```
Checking the response time and timestamp            ⌄
  ┌ Thought for 3s
  │ Interpreting a usage-page request from Firefox.
  │ Checking the response time and timestamp.
```

Ours:

```
Progress · 7 events · Freeda Desktop                ⌄     ← running
Thought for 6s · 7 events · Freeda Desktop         ⌄     ← finished
  ┌ Thought for 6s
  │ <reasoning prose>
  │ route: Chat Mode
  │ tool_start: exec
  │ tool_end: exec → exit 0
```

Rules, applied on both surfaces from one component each:

1. **One collapsed line.** Muted, 11–12 px, no border, no card, no spinner
   once finished. The spinner is only a small dot while `status === 'active'`.
2. **The primary text is the step** while running (newest reasoning tail or
   "Running <tool>…"), and **the duration** once finished — like Claude's
   "Thought for 3s".
3. **Expanded** shows the reasoning prose first, then the tool/event blocks
   as plain muted lines. No nested cards.
4. **The live tail sits under the line** only while collapsed; expanded shows
   the full reasoning, so nothing duplicates.
5. **No empty bubble.** The reply bubble is created on the first text chunk
   and disappears if the turn ends with no text. (Shipped on mobile.)
6. **Persist after completion.** The fold stays under its prompt; loading
   another chat clears the staged fold and rebuilds it from history.

Phones use `TurnProgress` (`index.tsx`), the workspace uses
`paintAdoptedProgress` (`workspace.py:1624`) — same fields, same rules; the
desktop one grows from "recovered turns only" to every turn.

---

## 5. Phases

### Phase 0 — shipped (mobile proof of concept, `d31c019` + this change)

- `TurnProgress` renders the phone's own turn and a recovered turn.
- Reasoning deltas captured into `localTurn`; live tail under the line;
  expand shows reasoning + events.
- Reply bubble created lazily; whitespace-only replies render nothing.
- Assistant answers get Freeda's portrait on the left
  (`assets/images/freeda-avatar.jpg`).
- `HtmlBubble` measures a content wrapper (`#m`) instead of
  `document.documentElement.scrollHeight`, so a bubble can shrink and no
  longer keeps a blank tail. Replies are `trimEnd`-ed.
- Stale-client "not connected" notice fixed (§2.4).

### Phase 1 — session-scoped journal (server, no UI)

1. `live_turn.py`: add `session` to the record and the path; add `seq`,
   `since()`, `sessions()`; keep `snapshot()` compatible.
2. `assistant.py:270`: pass `session` and `principal`.
3. `mobile_bridge.run_turn`: accept and forward the phone's conversation id.
4. Tests: extend `tests/test_live_turn.py` — two sessions do not overwrite
   each other; `since(seq)` returns only newer lines; `claim` is unchanged;
   the legacy single-file path still answers.

### Phase 2 — publish workspace code turns

1. Wrap the workspace `/api` code stream in `live_turn.begin/event/finish`
   using the OpenCode session id as `session`.
2. Map OpenCode parts to our kinds: text → `text`, reasoning → `reasoning`,
   tool part start/end → `tool_start`/`tool_end`, notices → `notice`.
3. Expose `live_turn_snapshot(session)` / `live_turn_since(session, seq)` on
   the workspace `Api` (`workspace.py:6716`).
4. Verify with a real code turn: `cat ~/.freeda/live/<owner>/<session>.jsonl`
   grows while the turn runs and ends with a `finish` line.

### Phase 3 — clients

1. **Desktop fold for every chat.** Create the fold in `botTurn()`
   (`workspace.py:1924`) as the first child of `.turn`; `appendTurnItem`,
   `toolStart`/`toolEnd` and the reasoning path mirror into it; history
   builds it from `transcriptItemsFrag` items (`workspace.py:2911`) plus
   `reasoning_store.load()` (already keyed by user-message anchor).
2. **Session-scoped adopt.** On entering a session, read
   `live_turn_snapshot(session)`; subscribe from the last `seq` instead of
   re-reading.
3. **Phone:** same, with the session id it already tracks in `chatState`; show
   a small "live in another chat" badge instead of adopting a foreign turn.
4. **Split notices.** `micNotice` for microphone/attachments only; a
   `statusNotice` with a 6 s timeout for chat/recovery messages.

### Phase 4 — fold polish

- Duration from `started_at`/`finished_at` in the header ("Thought for 6s").
- One shared reason/event list renderer per platform; no nested cards.
- Workspace: reuse `details.reason` styling (`workspace.py:126-139`) so
  reasoning is Markdown-rendered but muted, as today.

### Phase 5 — orbs (unchanged from the earlier plan)

1. **App icon / launch:** `mini-icon.png` does not exist; `macos_app.py` falls
   back to `freeda-avatar.png`. Generate it with `make_mini_icon.py` and
   point the `Identity` at it.
2. **Show/hide the large orb (Fork A):** `show_orb()`/`hide_orb()` around
   `_main_orb` (`freeda.py:2349`), driven by the mini orb's fan marker over
   the existing socket, persisted; the big orb's own close button keeps
   working.
3. **Smoother fan:** `mini_orb.py` `setRadial`/`renderRadialApps` already
   animate in CSS, but re-render on resize/panel toggle and race a
   `fan-settled` timeout, restarting transitions mid-flight. Render once,
   toggle a class, `transform:translate3d` + `will-change`, per-index
   `transition-delay`, reversed on close, no re-render while animating.
4. **Unify large + mini:** one process; `freeda` and `freeda mini` differ only
   in which window is revealed on start, with the large orb created lazily.

---

## 6. API sketch

```
POST /live/snapshot   {session?}            -> LiveTurnSnapshot
GET  /live/since      {session, seq}        -> {turn, seq, events[]}
WS   chat.live.subscribe {session, since}   -> frames {name:"live", ...}
WS   chat.live.unsubscribe {session}
POST /live/claim      {id, surface}         -> {claimed, turn}
```

`LiveTurnSnapshot` stays exactly as today
(`freeda-mobile/.../gateway.ts:32`): `id, source, origin, owner, mode,
prompt, status, text, reply, reasoning, error, events[]`. Adding `session`
and `seq` is additive.

---

## 7. Files to touch

| File | Change |
|---|---|
| `live_turn.py` | session key, `seq`, `since()`, legacy fallback |
| `assistant.py` | pass `session` + `principal` to `begin` |
| `mobile_bridge.py` | session in `run_turn`; `chat.live.*` subscribe frames |
| `workspace.py` | publish code turns; `Api` read/subscribe; fold in `botTurn`; fold from transcript items |
| `freeda-mobile/.../src/lib/gateway.ts` | `session`, `seq`, subscribe |
| `freeda-mobile/.../src/app/index.tsx` | session-scoped adopt; notice split |
| `tests/test_live_turn.py` | per-session isolation, `since()` |
| `mini_orb.py`, `freeda.py`, `macos_app.py` | Phase 5 |

---

## 8. Verification

- `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` — journal isolation and
  resume tests.
- Two-device check: start a code turn on the desktop, open the same session on
  the phone → fold appears with the same event count; kill and restore the
  phone's Wi-Fi mid-turn → the fold resumes at the next `seq`, not from zero.
- Two-session check: turn in A, open B on the desktop → B shows no fold, A's
  turn keeps running, and returning to A shows it still live.
- Finish: both surfaces show `Thought for Ns · N events`, expand matches,
  history reload shows the same fold.
- Phone: `npx tsc --noEmit`, `npx expo lint`; mobile layout checked on device.

## 9. Open questions

1. Should a finished turn keep its fold in history forever, or collapse into a
   one-line "Thought for 6s" that is also the whole fold? (Currently: keep.)
2. When another session is live, do we show a badge on its chat row, a toast,
   or nothing? Recommendation: badge on the row, no toast.
3. Do we backfill `reasoning_store` into journals, or read both shapes during
   a transition? Recommendation: read both for one release, backfill offline.