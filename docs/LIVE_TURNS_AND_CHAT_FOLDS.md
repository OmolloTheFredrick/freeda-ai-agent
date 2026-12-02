# Live turns, folds, and cross-surface continuity

Date: 2026-11-30 (rev 30)
Status: plan — mobile PoC shipped; server-side Phases 1–2 shipped; desktop
Phases 3.1 (turn fold) and 3.2 (session-scoped adopt) shipped; phone 3.3
session-scoped adopt (decision 0044) and the "live in another chat" badge
(decision 0045) shipped; phone 3.4 (notice split) shipped; Phase 4 fold polish
shipped (decision 0046); desktop narration fold shipped (decision 0047); phone
remote-turn narration fold shipped (decision 0048); watched-turn bubble fix
shipped (decision 0049); phone tail no-text-fallback fix shipped (decision 0050);
live narration persists until replaced shipped (decision 0051); the smoother app
fan shipped (decisions 0065, 0068, 0069, 0070); the launcher now runs as three
windows — orb, app fan and prompt box — by default, `FREEDA_MINI_SPLIT=0` to opt
out (decision 0078); mobile response actions, page-style replies and turn
provenance (decision 0126)
Basis: first-hand reading of `live_turn.py`, `assistant.py`, `mobile_bridge.py`,
`code_backend.py`, `local_qwen_client.py`, `workspace.py`, `reasoning_store.py`,
and the phone's `src/app/index.tsx`. File:line evidence is attached.

Scope: make a chat turn observable from any surface — live while it runs, and
coherent as history afterwards — and render every turn as one simple foldable
row (Claude-style). Mobile is the proof of concept; the desktop follows.

This revision ships the server half of the plan — **Phase 1** (a session-scoped
journal, `~/.freeda/live/<principal>/<session>.jsonl`, with `seq`/`since()`/
`sessions()` while `snapshot()` keeps answering from the legacy per-principal
document) and **Phase 2** (the workspace publishes a watched native OpenCode
session into that journal, `live_turn_snapshot(session)`/`live_turn_since` are on
the `Api`, and cross-surface **stop** is routed to the turn's owner). The client
half (Phase 3) is still open.

The prior round, still holding: the phone fold's live strip shows
the **response stream only** — a turn's text between steps, never its reasoning
(reasoning lives in the fold's Thought blocks). The server snapshot now publishes
the turn's **ordered `blocks`** too, so a turn watched from another surface (an
adopted live turn) renders the same `Response`/`Thought` foldables as the phone's
own turn, instead of only event rows until history lands. The prior round still
holds: while a turn runs its response stream is shown **whole** under the status
line — un-clipped, because the live text is replaced in place, so cutting it would
throw away what it replaced — and once the turn finishes that strip is **gone**,
leaving the narration only inside the fold body. Also still holding: history
carries the ordered `blocks`; the fold row is left-aligned with the bubble with
the portrait on its own header line; a live turn leads with a **descriptive step
label** (described tool call, `Reasoning`, `Responding`, `Routing to ...`, a
notice) plus a small **status dot**, a finished turn reads **`Completed`** with the
dot kept (steady green); label 12 px regular, dot 5 px; `N events • {device}` sits
far right by the chevron.

---

## 0. Verdict

The direction is right and most plumbing exists. Three assumptions in the
reports were wrong, and each is worth stating plainly:

1. **The block you hit is not the turn lock — it is a client-side navigation
   guard.** `SessionDrawer.tsx` refused to open/follow a chat while `busy`
   (`if (busy) { setError('Freeda is still working; …'); return; }`), with
   `busy={isThinking}`. The bridge's `TURN_LOCK` only guards *sending*
   (`mobile_bridge.py:1165`). Opening a session was always safe server-side.
2. **The reasoning channel was already separate.** What leaked into the answer
   was *narration text* between tool calls — the OpenCode text stream was
   concatenated (`"".join(answer_parts)`), so "Let me check…" and "Now I'll
   edit…" came back above the real reply. The fix is "answer = the last text
   block", not "hide reasoning".
3. **"Live across devices" is still only true for the newest turn per person.**
   `live_turn` keeps one slot per *principal*, not per session, and workspace
   code-mode turns never publish to it. That is the open work (§4), not
   something the pill or auto-scroll can fix.

Two things are genuinely missing and are the real gap: a **session-scoped
journal** (so a turn in chat A is not lost when chat B starts) and **publishing
workspace code turns** (the desktop mode that is invisible to the phone today).

---

## 1. What shipped this round

Mobile `expo-freda-mobile` + the Python behind it (working tree, this revision):

| Change | Where |
|---|---|
| Navigation never gated on a running turn | `SessionDrawer.tsx` (guard removed, `busy` prop dropped); `index.tsx` `startNewChat` + header New-chat button unblocked |
| `Refresh live turn` folded into a floating `Jump to latest` pill | `index.tsx` `JumpPill`, replacing the inline refresh row |
| Glow ring while a turn is live or the reader has scrolled up | `JumpPill` (`Animated.loop` on a ring) |
| Auto-scroll that follows the tail and lands on the latest turn | `index.tsx` `followTail` + `onScroll` + `onContentSizeChange` + `historyTick` |
| Final answer is the last text block, not the narration | `local_qwen_client.py` `_final_answer` at the OpenCode answer site |
| Fold on every turn, incl. history: a live turn leads with a **descriptive step** (described tool call, `Reasoning`, `Responding`, `Routing to …`, a notice) plus a dot; a finished turn leads with `Completed` and keeps the dot; `N events • {device}` sits far right, next to the chevron | `TurnProgress` `turnActivity`/`toolPhrase`/`StatusDot`/`meta`; `_history_turn` in `mobile_bridge.chat_history`; `historySnapshot()` |
| Metadata row under a finished reply (`mode · model · time · copy`) | `TurnMeta` in `index.tsx`; `meta` event from `gateway.chat`; history `turn` payload |
| Copy button | `expo-clipboard` (new dependency — needs a dev-build rebuild) |
| Tests | `tests/test_final_answer.py` |

### 1a. Fold polish (this revision)

| Change | Where |
|---|---|
| Narrated stream **rewritten in place** (cumulative chunks replace, deltas append, repeats ignored) and replaced by the final reply | `mergeLiveText()`; `index.tsx` `localStreamRef`/`localReasoningRef`; the ref resets at each tool/route/notice step |
| The **response stream** (text between steps) is shown **whole while the turn runs** (un-clipped, since it is replaced in place) and **dropped once it finishes**; reasoning is never shown in the strip — it stays in the Thought foldables | `TurnProgress` `cleanStream()`/`foldTail`, gated on `active` and reading `turn.stream || turn.text`; `ResponseBlock`/`ThoughtBlock` |
| **Events are collapsible blocks, hidden by default** (tool_start/tool_end paired), Claude-style | `foldEventBlocks()` + `EventBlock` in `index.tsx` |
| Turn keeps its **ordered parts** (`blocks`), so thoughts and response streams persist into history **and into an adopted live turn** | `TurnBlock` in `gateway.ts`; `LiveTurnSnapshot.blocks`/`HistoryTurn.blocks`; `_history_turn` builds them from the log row (dropping the last `text` block, the answer the bubble shows); `live_turn._apply_ops()` builds them per step for a turn watched from another surface |
| **Thought foldable per reasoning block**, wrapped **inside** the **Response** foldable for the stream that follows; tool/notice rows sit between; a trailing thought stands alone. All expandable, all kept in the turn's fold | `ThoughtBlock`, `ResponseBlock`, `foldNodes()` in `index.tsx`; the live turn tracks blocks in `handleSend` (`localBlocksRef`, `mergeBlock`/`pushBlock`/`step`); history carries them through `historySnapshot()` |
| Device word and mode are **lower case** (`mobile`, `code mode`) | `liveDeviceShort().toLowerCase()`; `{modeName.toLowerCase()} mode` |
| Fold text summarized (markup/fences stripped, cut at a sentence) and made larger/brighter | `summarize()`; the live strip uses `cleanStream()` (same cleanup, no cut); `foldTitle`/`foldTail`/`foldDetail` styles |
| **One portrait per turn**, on its own header line with `Freeda` + the turn's mode; the name is **white** in the desktop's typography (`13 px/600`, `-0.2` tracking; mode the muted `11 px` tag). The fold row below spans the full width and **left-aligns with the reply bubble** | `TurnProgress` `turnRow` (now a column)/`turnHead`/`turnName`/`turnMode`/`foldLine`; `replyIndent` (indent removed); `htmlBubbleWidth` widened to `screenWidth - 32` |
| Folds on **every** turn, chat modes included | `chat_history` non-code branch attaches `_history_turn` |
| Fold line: a live turn leads with a **descriptive step** — a described tool call (`Reading a file`, `Editing a file`, `Running a command`, `Searching the code`, ...), `Reasoning`, `Responding`, `Routing to …`, `Switching to …`, or a notice — plus a **status dot** (pulsing while live, red on error, steady green when done); a finished turn leads with **`Completed`** and keeps the dot; the label is 12 px regular (not bold) and the dot 5 px; `N events • {Device}` is pushed to the **far right next to the chevron**, separated from the lead; **`Active on {Device}`** on its own row; the spinner is gone; a wider gap separates the fold from the reply bubble | `TurnProgress` `turnActivity`/`toolPhrase`/`pendingTool`/`StatusDot`/`meta`; `foldRow`/`foldLead`/`foldMetaGroup`/`statusDot`; `replyIndent.marginTop` |
| Jump-to-latest is a **round icon**; its ring pulses **only while a turn is live** | `JumpPill`; `glowPill = isThinking || liveRecovery?.status === 'active'` |
| Takeover control is an **icon-only round button**, bottom-right, shown **only while a turn is live** on another device | `workHere`; `liveRecovery?.status === 'active'`; `liveDeviceShort('phone')` in the label |
| Each turn renders **exactly once**: the live snapshot is not adopted when the phone's own local turn or the loaded history already shows it | `adopted` guard (`!localTurn && !historyHasLive`); `historyHasLive` compares the snapshot prompt with the last user bubble |
| Metadata row is **`model • time • Copy`**, left aligned, only once the reply exists | `TurnMeta`; `turnMeta`/`turnMetaText`/`turnMetaDot` |
| Mode pills horizontally scrollable, gear pinned, **hidden by default** | mode bar in a horizontal `ScrollView`; `showModes` defaults `false` |
| Prompt images render as thumbnails; raw `<attachments>` XML never shows | `_file_chip` in `mobile_bridge.chat_history`; `stripAttachments()` on the adopted prompt and any user bubble |

Earlier in this session (already committed): `d31c019` mobile fold + portrait +
whitespace fix, `17715ce` stale-client "not connected" fix, `96385c5` the first
draft of this plan + decision 0028.

Verified: mobile `npx tsc --noEmit` exit 0; `npx expo lint` unchanged at 10
pre-existing problems; `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`
**460 passed**.

---

## 2. Corrections, with evidence

### 2.1 The "Continue" block is client-side (fixed)

The drawer refused navigation while a turn ran. The bridge never did: only
`run_chat` checks `TURN_LOCK` (`mobile_bridge.py:1165`), and it guards *sending*.
`chats.open` / `chats.new` / `chats.follow` (`mobile_bridge.py:626-661`) do not
look at busy. **Fix:** removed the guard so opening, following and starting a
chat always work; a turn can be watched or stopped from any surface.

### 2.2 The live slot is per principal, not per session

`begin()` replaces one document (`live_turn.py:104-115`) with no session field.
A turn in session A vanishes when session B starts. `since(seq)` and a
session-keyed path are the fix (§4.1).

### 2.3 Workspace code mode does not publish

`live_turn` is imported only in `mobile_bridge.py` (`:1095`, `:1106`) and
`assistant.py` (`:263`). `workspace.py` only calls the `live_turn_snapshot` RPC.
Code turns stream from the OpenCode server through the workspace's own `/api`
path, so the desktop mode you use most is the one the phone cannot see (§4.2).

### 2.4 "Not connected" was a stale client (fixed, committed)

A turn captured its `GatewayClient`; after a reconnect the turn's `finally`
called `refreshLiveTurn()` on the dead socket → `not connected`
(`gateway.ts:405`), left under the composer while the header said Connected.
Fixed with `gatewayRef`, transport failures ignored, and the notice cleared on
ready (`17715ce`).

### 2.5 Narration leaked because text was concatenated (fixed)

`assistant_blocks` already separates `text` / `reasoning` / `tool`, and merges
consecutive text (`local_qwen_client.py:2121-2142`). The answer was
`"".join(answer_parts)`. **Fix:** `_final_answer(blocks, parts)` returns the
last text block; the whole stream still lands in `blocks` for the fold.

### 2.6 `assistant.ask` dropped the principal (latent)

`assistant.ask` resolves `principal` (`assistant.py:267`) but calls
`live_turn.begin(t, source, mode_name)` without it (`:270`); `run_turn` passes it
(`:1107`). Latent today, a cross-principal leak tomorrow. Pass it (§5, Phase 1).

### 2.7 A restart-cut turn lost its assistant row (fixed)

Status note, 2026-11-28: a code turn wrote its user row before it ran and its
assistant row only after the stream completed, so a stop, an error or an
in-place restart that skipped the append left the prompt with an empty fold — the
reply, thoughts, tool calls and events gone (incident 005). The session journal
kept them all along, so `live_turn.recover_turns` now refolds a finished turn the
conversation log missed onto the log when history is read (desktop
`WorkspaceApi._recover_lost_turn`, phone `mobile_bridge.chat_history`), an orphan
first reconciled to `stopped`. Recorded as decision 0092 and
`IMPLEMENTATION_PLAN.md` §22.17; this is the history half of the fold-continuity
work, not a change to the live fold itself.

---

## 3. What is already true

| Capability | Evidence | State |
|---|---|---|
| Turn persisted outside the UI | `live_turn.py:98/:123/:157/:190` | done |
| Survives socket drops | `~/.freeda/live_turn.json`, atomic write `:83` | done |
| Per-principal isolation | `_path()` `:47` | done |
| Approval handover | `claim()` `:215`; RPC in both bridges | done |
| Phone recovers + polls live | connect `.then` → `liveTurn()`; 1.5 s poll | done |
| Desktop recovers a turn | `workspace.py:1774`, `:1743` | done |
| Reasoning survives a turn | `reasoning_store.py:25/:40` | done |
| Fold for the phone's own + recovered turns | `index.tsx` `TurnProgress` | done |
| Fold + metadata for history (code mode) | `_history_turn` → `chat_history` | done (this rev) |
| Session-scoped live turns | — | **missing** (§4.1) |
| Workspace code turns published | — | **missing** (§4.2) |
| Cross-surface stop | — | **missing** (§6.2) |

---

## 4. Target architecture (the real unblockers)

### 4.1 One journal per session

```
~/.freeda/live/<principal>/<session>.jsonl
```

- one line per mutation: `{seq, at, turn, type, ...}`;
- first line per turn: `{type:"turn", id, prompt, source, origin, owner, mode,
  status:"active", started_at}`;
- then `{type:"text"|"reasoning"|"tool_start"|"tool_end"|"route"|"notice"|
  "brain_switch"|"error", data}`;
- last: `{type:"finish", status, reply, error, finished_at}`.

`snapshot(session)` folds the journal to the dict shape clients already consume,
so `LiveTurnSnapshot` only gains additive `session`/`seq`. `since(seq)` returns
deltas for a reconnecting client. Keep `~/.freeda/live_turn.json` as a
compatibility read for one release.

### 4.2 Publish from every producer

| Producer | Where | Change |
|---|---|---|
| Phone / Telegram | `mobile_bridge.run_turn:1107` | pass the phone's session id |
| Orb / desktop chat | `assistant.ask:270` | pass `session` **and** the resolved `principal` |
| Workspace code mode | `workspace.py` `/api` stream | **new**: wrap the OpenCode stream in `begin/event/finish` using the OpenCode session id |
| Workspace non-code | via the orb path | covered |

The workspace is a pywebview app, so the wrapper lives in its Python `Api`
class next to `live_turn_snapshot` (`workspace.py:6716`), not in page JS.

### 4.3 Subscribe, don't poll

Add `chat.live.subscribe {session, since}` pushing `{name:"live", ...}` frames;
keep the 1.5 s poll as a fallback for the pywebview channel for one release.

### 4.4 The fold is a view of the journal

The fold renders exactly the folded turn. History replay uses the same journal
(linked by session); `reasoning_store` stays only for old turns until backfilled.

**Shipped 2026-11-28 (decision 0105):** the journal now folds an explicit
`phase`/`activity` (`live_turn.phase_for`) — `thinking`, `routing`, `reasoning`,
`responding`, `tool` (with a tool label and a one-line detail), `notice`,
`brain_switch`, `error`, `complete` or `stopped`. The phone's own turn gets one
`status` frame per phase change from `mobile_bridge.run_turn`, and a watched turn
reads the same fields from `snapshot`/`chat.live`, so both surfaces name the same
step. Tool args and results are forwarded (capped at 2000 characters) rather than
reduced to the tool's name. The **status bar shows the label only** ("Reading a
file", "Running a command"); arguments and results stay in the fold's tool rows.
This supersedes the "infer the label from the last chunk" wording above; the
client keeps that path as a fallback for older turns.

---

## 5. The fold UX (Claude-style)

Claude:

```
Checking the response time and timestamp            ⌄
  ┌ Thought for 3s
  │ Interpreting a usage-page request from Firefox.
```

Ours (white name + mode header, then a full-width status line that lines up with the reply bubble, expand, metadata):

```
(◉) Freeda  code mode
    ● Calling shell                 7 events • mobile             ⌄   ← running
    Reading the bridge, then I'll edit the fold   ← shown whole while running
(◉) Freeda  code mode
    ● Completed                     7 events • mobile                ⌄   ← finished
    Active on desktop                                   ← only if owned elsewhere
    ▸ Response — the request is small...            ›   ← tap: stream + its thoughts
    │   ▸ Thought — interpreting the request        ›
    ✓ Ran shell                                     ›   ← tap to open
    ✓ Ran read                                      ›
    [ reply bubble ]
    opencode/big • 14:32 •                           ⧉ Copy
```

Rules, one component per platform:

1. **One portrait per turn.** Freeda's avatar sits on the turn's header line
   (small, `18×18`, radius 6), with her name and the turn's mode
   (`Freeda  code mode`): the name **white** in the desktop's display type
   (`13 px`, weight 600, `-0.2` tracking), the mode as the muted, **lower-case**
   `11 px` tag. The fold row sits below, spanning the full width and **left-
   aligned with the reply bubble**; the reply repeats **no** avatar and needs no
   indent.
2. **Always at the start of the turn.** The fold (and its portrait) renders for
   every turn — live, recovered, and history, chat modes included.
3. **One collapsed line, split left/right.** While the turn runs the lead names
   the **step in flight** with a short description: a tool call (`Reading a
   file`, `Editing a file`, `Running a command`, `Searching the code`, ...),
   `Reasoning`, `Responding`, `Routing to …`, `Switching to …`, or a notice. A
   small **status dot** sits before it — pulsing while live, red on error, and a
   steady green once the turn is over. When it is over the lead reads
   **`Completed`** (the dot stays). The label is 12 px regular, not bold, and the
   dot is 5 px. The event count and device sit at the **far right, next to the
   chevron**, so they read apart from the lead:
   `Reasoning            12 events • mobile ⌄`. Count omitted when there are
   none, **no `Freeda` prefix**, device **lower case**. `Active on {device}` sits
   on its own row when a different device owns the approvals. No spinner; a wider
   gap sits between the fold and the reply bubble.
4. **Response stream rewritten in place, shown whole while live.** `mergeLiveText()`
   replaces a cumulative chunk, appends a delta, and ignores a repeat, so the text
   never duplicates; the ref resets at each tool/route/notice step, so each
   in-between response is its own block. While the turn runs, the **current
   response stream** is drawn **whole** under the status line (`cleanStream()`, no
   clipping) — since the live text is rewritten in place, a clipped preview would
   throw away what it replaced. The strip reads the text stream only, never the
   reasoning (reasoning stays in the fold's Thought blocks). Once the turn finishes
   that strip is removed, and the stream is readable only by opening the fold. The
   final reply replaces the last block in the answer bubble.
5. **The body is ordered parts, each expandable.** Expanding the fold walks the
   turn's blocks in order: a **Response** foldable (the streamed text) wraps the
   **Thought** foldables that preceded it, and each tool/notice row (`Ran shell`)
   sits between them, opening for its arguments and output. A trailing thought
   with no following response stands alone. `tool_start`/`tool_end` for the same
   tool fold into one row, the reasoning/narration rewrite in place, and the last
   text block (the reply) is dropped so it is not shown twice. All of it stays in
   the turn's fold after it ends — including in history, which now carries the
   ordered `blocks` through `historySnapshot()`.
6. **No empty bubble** — the answer bubble is created only on the final reply.
7. **Metadata** — `model • time • Copy`, left aligned — under the finished reply,
   and only once that reply exists; the mode reads at the top, so it is not
   repeated.
8. **Takeover** — a turn live on another device shows an icon-only round button
   at the bottom-right (only while that turn is live), so the transcript never
   has to be scrolled to it.
8a. **One render per turn.** A finished turn must not appear twice: the live
   snapshot is dropped when the phone's own local turn is on screen, and when the
   loaded history already carries it (same prompt as the last user bubble).
9. **History keeps its fold**, rebuilt from `code_backend.read_turns` stored
   blocks (reasoning/text/tool) plus the `reasoning`/`model`/`ts` fields; prompt
   images render as thumbnails, never the raw `<attachments>` XML.

The mode-pill bar is hidden by default and toggled from the header.

Duration ("Thought for Ns") needs turn timestamps in the journal; it is the one
remaining header refinement (§7, Phase 4).

---

## 6. Auto-scroll, jump-to-latest, and stop

### 6.1 Auto-scroll (shipped)

`followTail` is true until the reader scrolls up (`onScroll` distance < 56 px).
`onContentSizeChange` chases the tail only while following, so a finishing turn
(or an HTML bubble settling) no longer drags the view up. Entering a chat bumps
`historyTick`, which jumps to the newest turn unanimated.

### 6.2 Jump to latest + glow (shipped)

A floating round `JumpPill` icon replaces `Refresh live turn` (its label text is
gone). It shows when the reader has scrolled up or a live turn arrived that is
not on screen (`liveUnseen`, set on connect when the live prompt is not the last
message). Its ring pulses **only while a turn is live**
(`isThinking || liveRecovery?.status === 'active'`), not merely because the
reader scrolled up. Pressing it fetches and appends the current live/latest turn
and scrolls down.

### 6.3 Stop is still local-process only (open)

The phone's Stop calls `chat.stop` → `client.abort()` (`mobile_bridge.py:1236`),
which aborts the bridge's *own* client. A turn owned by the desktop process
cannot be stopped from the phone yet. Observe is now fine (navigation is free and
the live turn is visible); **stop needs a routed IPC to the turn's owner**, which
is Phase 2/3 work alongside publishing.

---

## 7. Phases

### Phase 0 — shipped (mobile PoC)

`d31c019`, `17715ce`, `1e45588`, `97927d8`, `ff03c92`, `c89b57d`, `98cb6a6`,
`9bf2ff4`, plus this revision: fold for the phone's own + recovered turns, lazily
created reply bubble, trailing-whitespace and `HtmlBubble` height fixes, portrait,
stale-client notice fix, navigation unblock, auto-scroll, jump-to-latest,
the fold label (descriptive step + status dot while live, `Completed` with the dot when over), the live response stream shown whole while running (dropped to the fold when done), history folds, the metadata row,
collapsible event blocks, one white-`Freeda` portrait per turn with the mode,
folds on every turn, round jump icon glowing only while live, scrollable +
hidden-by-default mode bar, prompt-image thumbnails, `model • time • Copy`,
in-place narration, the icon-only bottom-right takeover, the
un-indented full-width reply, and the thought/response foldables (thoughts
wrapped inside the response that follows, all persisted into the turn's fold).

### Phase 1 — session-scoped journal (server, no UI) — shipped

1. `live_turn.py`: add `session` to the record and path; add `seq`, `since()`,
   `sessions()`; keep `snapshot()` compatible.
2. `assistant.py:270`: pass `session` and `principal`.
3. `mobile_bridge.run_turn`: accept and forward the phone's conversation id.
4. Tests: two sessions do not overwrite; `since(seq)` returns only newer lines;
   `claim` unchanged; legacy file still answers.

Shipped as described: `begin(..., session=...)` writes both the journal and the
legacy document; session identity is the Freeda conversation (`code_backend.conversation()`
for code, the client's active transcript stem otherwise) via `live_turn.session_for`.
`mobile_bridge` gained `chat.live`/`chat.live.since` session support.

### Phase 2 — publish workspace code turns — shipped

1. Wrap the workspace `/api` code stream in `live_turn.begin/event/finish` using
   the OpenCode session id.
2. Map OpenCode parts to our kinds (text/reasoning/tool_start/tool_end/notice).
3. Expose `live_turn_snapshot(session)` / `since(session, seq)` on the `Api`
   class (`workspace.py:6716`).
4. Route cross-surface **stop** to the turn's owner process.
5. Verify with a real code turn: `cat ~/.freeda/live/<owner>/<session>.jsonl`
   grows while running and ends with a `finish` line.

Shipped: `WorkspaceApi._live_publish` maps the watched session's stream
(`watch_project_session`) into the journal, gated on `not self._active` so a turn
`assistant.ask` already journals is not published twice; `unwatch_project_session`
finishes it. Cross-surface stop is a marker file `~/.freeda/live/stop-<turn_id>`
(`request_stop`/`stop_requested`); the owner notices it at its next stream event.
Step 5's on-device `cat` is the remaining manual check (Phase 3 makes the reader).

### Phase 3 — clients

1. **Desktop fold for every chat.** Build it in `botTurn()` (`workspace.py:1924`)
   as the first child of `.turn`; mirror `appendTurnItem`, tool start/end and the
   reasoning path; build history folds from `transcriptItemsFrag`
   (`workspace.py:2911`). **Shipped (rev 17).** The desktop now builds the fold in
   `botTurn`, routes work into the fold body through `turnBody`/`setFold`, settles
   the line to `Completed`/`Failed`, rebuilds history folds in
   `transcriptItemsFrag`, keeps one fold across an older-page merge, and paints an
   adopted turn from the snapshot's `blocks` (decision 0042). A backend/model
   attribution line is kept off the fold label, so a reloaded code turn still
   reads `Completed` rather than duplicating its chip (decision 0043). The phone's
   live narration tail is dropped on the desktop: the reply bubble already shows
   the stream, so a second copy would double it.
2. **Session-scoped adopt.** Read the session's snapshot on entry; subscribe from
   the last `seq` instead of re-reading. **Shipped (decision 0041);** the desktop
   resolves the session the window shows and the poll stops when it changes.
3. **Phone:** session-scoped adopt with the id in `chatState`; show a "live in
   another chat" badge instead of adopting a foreign turn. **Adopt shipped
   server-side (decision 0044):** the bridge resolves the phone's journal session
   with `live_turn.session_for(phone_mode(), client)` (the key turns are journaled
   under) rather than reading `chatState.active` — which is a transcript name, not
   the journal key — so `chat.live`/`chat.live.since`/`chat.stop` and the claim
   are scoped to the shown session with no phone rebuild. **Badge shipped
   (decision 0045):** `live_turn.elsewhere` reports the newest active turn in a
   different session (read from the per-principal, cross-session document), the
   bridge folds it into the `chat.live` reply as `elsewhere`, and the phone shows
   a calm "Live in another chat" pill (top-left) instead of adopting a foreign
   turn. It is refreshed on connect/resume/jump-to-latest, matching the phone's
   no-idle-poll design.
4. **Split notices:** `micNotice` for mic/attachments only; a `statusNotice` with
   a timeout for chat/recovery messages. **Shipped (rev 20).** `micNotice` now
   carries only microphone and attachment problems (permission, transcription,
   file size, picker errors); a failed live-turn refresh, a Work-from-here
   result, a failed mode switch or new chat go to `statusNotice`, which clears
   itself after 4.5s. Both clear on a fresh socket.

### Phase 4 — fold polish

**Shipped (rev 21, decision 0046).**

- Duration from `started_at`/`finished_at` ("Thought for 6s"): a finished fold
  leads with the journal's elapsed time where the stamps exist (adopted turns on
  both surfaces; the desktop's own turn is timed from start to finish), else
  `Completed`. History rows carry only a finish time, so a stored turn still reads
  `Completed`.
- Reconcile history event counts with the live count: the phone now counts
  durable **steps** (tool calls + reasoning segments) rather than raw events, so
  route/notice rows and the answer text no longer inflate the live count and a
  turn reads the same live and from history. The desktop already counted steps.
- One shared reason/event renderer per platform: the desktop extracts
  `reasonCard` for live, adopted and history reasoning; adopted tool blocks paint
  through `historyTool` (the live/history card); adopted notices/routes use
  `itemNode`. The phone already shared one `TurnProgress` renderer.

### Phase 4 follow-up — narration folds, only the reply stays (rev 22–23, decisions 0047–0048)

The desktop used to keep every narration segment as its own reply bubble.
In-between text now behaves like the phone's fold:

- When the next part starts -- a new text part, a thought, a tool call, a
  notice, or a context compaction -- the text on screen folds into the fold body
  as a collapsed `response` row (`answerCard`) and its bubble is removed. So a
  running turn replaces the current narration in place instead of stacking
  bubbles, and a finished turn keeps one visible bubble: its final response.
- Three paths get the same rule: the turn this window drives through `onEvent`
  (`foldTextPart` at each structural boundary), the watched OpenCode transcript
  (`liveFoldText`), and history (`transcriptItemsFrag` keeps only the last
  assistant text per turn as a bubble; the older-page merge folds the older
  page's reply before the newer content moves across).
- `answerCard` is tagged `data-narration`, so `foldWorkCount` still counts
  thoughts, tools and notices -- folding reply text into the body does not
  inflate the step count.

The phone carried the same rule for a turn it *watches* (rev 23, decision 0048).
The adopted (remote) block rendered `TurnProgress` -- whose fold tail shows the
in-flight text while the turn is active -- and then a reply bubble with the same
text, because `adoptedText` fell back to the streaming `text` (`reply` is set
only at `live_turn.finish`). The bubble is now gated on `adopted.status !==
'active'`: while the turn streams, the fold is the only place its narration
appears (the tail when collapsed, the body's Response block when open), and a
completed turn arrives as history with its reply bubble and fold.

The desktop's own adopted path had a related bug (rev 24, decision 0049). It drew
the whole joined `text` -- every part concatenated -- into one bubble, so each
narration part appended instead of replacing the last. `_fold_journal` now exposes
`stream` (the trailing text part, empty once a tool follows), and the adopted
bubble draws `stream` while running and `reply` when finished; a new part
replaces it in place. Earlier text parts fold into the body as `answerCard` rows
and the trailing part is left out of the body. The phone's fold tail already
prefers `stream`, so it now replaces in place too with no phone change.

That "no phone change" claim was wrong (rev 25, decision 0050). The phone tail
read `turn.stream || turn.text`, and the server sets `stream` to "" whenever a
tool/reasoning follows the text part, so in that window the phone fell back to
the joined `text` and showed every part at once. `TurnProgress` now reads
`turn.stream` and falls back to `text` only when the snapshot carries no parts at
all (`blocks` empty); a snapshot with parts and no in-flight text shows nothing in
the tail. A JS bundle reload is needed for the phone to pick this up.

The narration then flashed for a moment and vanished (rev 26, decision 0051). When
a tool or thought followed a text part, `stream` (the *trailing* block) became ""
and both own-turn renderers folded the bubble into the collapsed body on the
boundary, so the surface lost what it was showing. `stream` is now the *latest*
text block -- persisted across a tool or thought -- and every surface keeps the
narration on screen until the next text part replaces it, folding then. The
desktop own live path folds only from `liveTextStart`, the pyclaw path marks the
part done and folds on the next `appendText`, and the phone's local `step()` no
longer clears its tail. A finished turn is unchanged: the last text is the answer,
earlier parts fold, and the tail is hidden once the turn stops.

### Phase 5 — orbs

App/launch icon and unify large + mini (**shipped**, decision 0076: the fan
gains a Freeda marker that wears the launcher's own Dock face, raises the big
orb when it is up and starts it when it is not; both orbs adopt one Dock
identity, `FREEDA_IDENTITY`); show/hide a standalone orb (open); smoother fan
(**shipped**, decisions 0065,
0068 and 0069: reuse markers on resize; fast, unstaggered close; hold the
window at fan size until the markers retract, and build them before the open
class so the first open animates too; and drop both the synchronous display and
the resize animation on the native frame change so the orb holds its bottom-right
corner instead of flashing to the window's top-left, decision 0069's animation
having been superseded by decision 0070; a 0072 attempt to blank the prompt box
for that frame change was reverted because it brought the jump back, decision
0074; and the multi-window launcher that removes the cause — a fixed orb window,
an app-fan window and a prompt-box window, so opening the box never resizes or
overlaps the fan — **now on by default, with `FREEDA_MINI_SPLIT=0` to opt out**,
decisions 0075 and 0078).

---

## 8. Files touched

| File | Change |
|---|---|
| `local_qwen_client.py` | `_final_answer`; OpenCode answer = last text block |
| `mobile_bridge.py` | `_history_turn` builds `blocks` (reasoning/text/tool, last text dropped) + tool `events`; assistant metadata in `chat_history` (code and chat modes); `_file_chip` thumbnails; attachment strip on user rows |
| `freeda-mobile/.../src/lib/gateway.ts` | `TurnBlock`, `HistoryTurn.blocks`, `LiveTurnSnapshot.blocks`; `HistoryTurn`, `HistoryMessage.turn`, `LiveTurnSnapshot.stream`, `meta` event; `tool_start.args`/`tool_end.result` |
| `freeda-mobile/.../src/components/SessionDrawer.tsx` | navigation never gated |
| `freeda-mobile/.../src/app/index.tsx` | unblock, auto-scroll, `JumpPill`, `TurnMeta`, history folds, fold polish (`summarize`, `mergeLiveText`, collapsible `EventBlock`s, white-`Freeda` header, full-width reply, bullet fold line + `Active on {device}`, `model • time • Copy`, icon-only bottom-right takeover, round glow-only-when-live pill, scrollable + hidden mode bar, `stripAttachments`), `ThoughtBlock`/`ResponseBlock`/`foldNodes` + live block tracking, one-render-per-turn guard, `historySnapshot` carrying `blocks`, header-line portrait with the full-width fold row aligned to the bubble, descriptive step label (`turnActivity`/`toolPhrase`/`pendingTool`) + 5 px status dot (pulsing live, red error, green done) and `Completed` when over, 12 px regular lead, event count/device pushed right by the chevron, wider fold-to-bubble gap, live response stream shown whole (un-clipped) while running and dropped to the fold when done, `TurnProgress` reads the stream only (`stream || text`, no reasoning) |
| `tests/test_final_answer.py` | answer + history-fold tests |
| `live_turn.py` | Phases 1–2: session journal + `seq`/`since()`/`sessions()`/`session_for`, cross-surface stop markers; `snapshot(session)` fold |
| `assistant.py`, `mobile_bridge.py`, `workspace.py` | Phases 1–2: session wiring in `ask`, `chat.live`/`chat.live.since`/`chat.stop`, the workspace publisher (`_live_publish` et al.), `live_turn_snapshot(session)`/`live_turn_since`, routed stop |
| `tests/test_live_turn.py` | session journal, `since`, legacy read, claim-on-session, workspace publisher; `claim(session)` reads the named journal (decision 0044) |
| `live_turn.py`, `mobile_bridge.py`, `workspace.py` (phone/desktop session-scoped claim, decision 0044) | `_fold_journal` folds a `claim` row (`owner`/`taken_over_at`); `claim(turn_id, surface, principal, session)` records the claim in that conversation's journal and mirrors it into the legacy document (`_claim_legacy`); `mobile_bridge._live_session` resolves `live_turn.session_for(phone_mode(), client)` for `chat.live`/`chat.live.since`/`chat.stop`/`live_turn_claim`; the desktop claim passes `_live_view_session()` |
| `live_turn.py`, `mobile_bridge.py`, `gateway.ts`, `index.tsx` (phone "live in another chat", decision 0045) | `live_turn.elsewhere` (newest active turn in a different session, from the per-principal document); `chat.live` reply gains `elsewhere`; `LiveTurnSnapshot.elsewhere?`; phone `elsewhereLive()` helper, `liveElsewhere` state set on connect/resume/refresh, and a "Live in another chat" pill (top-left) instead of adopting a foreign turn |
| `freeda-mobile/.../src/app/index.tsx` (notice split, rev 20) | `statusNotice` state + 4.5s auto-clear effect; chat/recovery messages (live-turn refresh, Work-from-here, mode switch, new chat) routed to it; `micNotice` keeps microphone/attachment problems only; both cleared on a fresh socket; neutral `statusNotice` style |
| `workspace.py`, `index.tsx`, `gateway.ts` (fold polish, Phase 4, decision 0046) | duration `Thought for Ns` from `started_at`/`finished_at` (`foldElapsedMs`/`foldDuration` on desktop, `turnElapsedMs`/`formatDuration` on phone; the desktop's own turn timed start→finish); phone fold meta counts durable steps (tool + reasoning blocks) not raw events; one desktop `reasonCard` for live/adopted/history, adopted tools through `historyTool`, adopted notices/routes through `itemNode` |
| `workspace.py` (desktop fold, decision 0042) | `botTurn` builds a `.fold` per turn (dot, label, meta, chevron, tail) with work in `.fold-body`; `turnBody`/`turnFold`/`setFold`/`foldMetaText` helpers; `appendTurnItem`, `startTurn`/`finish`, `appendReasoning`, `toolStart`/`toolEnd`, `appendText`, compaction, live/adopt/history render all route through the fold; `adoptLiveTurn` paints the fold from `snapshot.blocks` (`adoptedBlockNode`/`foldActivity`); `loadOlderTranscript` merges one fold across a page boundary |
| `tests/test_workspace_fold.py` | structural guard: collapsed-by-default rule, work routed to the body, history `Completed` fold, single fold after an older-page merge; Phase 4 guards (duration label, one reasoning renderer, one tool renderer); narration-fold guards (boundary folding, one bubble per part, live/history/merge folding, narration not counted as a step) |
| `workspace.py` (narration fold, Phase 4 follow-up, decision 0047) | `answerCard` + `foldTextPart`; boundaries fold the text on screen instead of discarding it (own turn, watched transcript, history, older-page merge); `foldWorkCount` skips `data-narration` |
| `freeda-mobile/.../src/app/index.tsx` (phone remote-turn fold, decision 0048) | the adopted block's reply bubble is gated on `adopted.status !== 'active'`, so while a watched turn streams its narration lives only in the fold (tail when collapsed, Response block when open); a completed turn arrives as history |
| `freeda-mobile/.../src/app/index.tsx` (phone tail, decision 0050) | `TurnProgress` narration reads `turn.stream` and falls back to `turn.text` only when the snapshot has no parts (`blocks` empty), so a finished part (server `stream` "") no longer reproduces the joined `text` in the tail |
| `live_turn.py`, `workspace.py`, `freeda-mobile/.../src/app/index.tsx` (narration persists, decision 0051) | `_fold_journal` sets `stream` to the last text block (not the trailing one); `paintAdoptedProgress` drops the last text block; `liveFoldText` is called only from `liveTextStart`; the pyclaw path marks `curTextDone` and folds on the next `appendText`; the phone's `step()` keeps `localStreamRef` and the text branch resets its merge base when the trailing block is not text |
| `live_turn.py`, `workspace.py` (watched-turn bubble, decision 0049) | `_fold_journal` sets `stream` to the trailing text part; `updateAdoptedLive` draws `stream`/`reply` (not joined `text`) and replaces on a new part; `adoptedBlockNode` folds text as `answerCard` and `paintAdoptedProgress` drops the trailing text block |
| `tests/test_mobile_live_turn.py` | structural guard: the adopted reply bubble waits until the turn stops, and the fold keeps the live text in its tail while the turn runs |
| `freeda-mobile/.../src/lib/gateway.ts` | `LiveTurnSnapshot.session`/`seq` |

---

## 9. Verification

- `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` — **715 passed** (703
  baseline + 9 desktop-fold guards + `claim(session)` + `elsewhere`).
- Desktop script: `node --check` on the page's main `<script>` body — exit 0.
- Desktop fold (rev 17): each turn renders one fold line with the work behind it
  and the reply bubble below; live turns lead with the step in flight and a
  pulsing dot, finished turns read `Completed` with a steady green dot, errors
  read `Failed` in red; history and recovered turns rebuild the same fold, and an
  older-page merge never leaves two fold lines.
- Mobile: `npx tsc --noEmit` exit 0; `npx expo lint` unchanged (10 pre-existing).
- Two sessions on one principal: each keeps its own journal (test), and
  `since(session, seq)` returns only the records after `seq` (test). A session
  turn is still readable from the legacy `snapshot()` (test). A watched OpenCode
  session is published to its journal and ends with a `finish` line (test).
- Phone session-scoped read/claim (decision 0044): a claim of an older-but-active
  session turn fails on the legacy document (newest `begin` wins) and succeeds
  when the session is named, recording a `claim` row that folds into `owner`
  (test `test_claim_reads_the_named_session`); the bridge resolves
  `live_turn.session_for(phone_mode(), client)`, the same key `ask` journals
  under, so no phone rebuild is needed.
- Phone "live in another chat" badge (decision 0045): `live_turn.elsewhere`
  returns the newest active turn in a different session, is idle for its own
  session, idle once that turn finishes, and idle for a session-less turn (tests
  `test_elsewhere_reports_a_turn_in_another_session`,
  `test_elsewhere_ignores_a_session_less_turn`); the bridge folds it into
  `chat.live` as `elsewhere`, and the phone renders the pill instead of adopting.
  Mobile: `npx tsc --noEmit` exit 0; `npx expo lint` unchanged (10 pre-existing).
- Phone notice split (rev 20): `micNotice` carries only microphone/attachment
  problems; chat/recovery messages (live-turn refresh, Work-from-here, mode
  switch, new chat) go to `statusNotice`, which clears itself after 4.5s; both are
  cleared on a fresh socket. Mobile: `npx tsc --noEmit` exit 0; `npx expo lint`
  unchanged (10 pre-existing).
- Fold polish (Phase 4, decision 0046): a finished fold reads `Thought for Ns`
  from the journal's stamps (the desktop's own turn is timed start to finish),
  falling back to `Completed` when the stamps are absent (history rows carry only
  a finish time); the phone's meta counts durable steps so the live and history
  counts agree; the desktop renders reasoning through one `reasonCard` and
  adopted tools/notices through `historyTool`/`itemNode`, with no duplicate
  markup. Tests: the three structural guards in `tests/test_workspace_fold.py`.
  Mobile: `npx tsc --noEmit` exit 0; `npx expo lint` unchanged (10 pre-existing).
- Narration fold (Phase 4 follow-up, decision 0047): while a turn runs its
  narration replaces the text on screen in place; when the next part starts
  (text, thought, tool, notice, compaction) the finished part moves into the fold
  body as a collapsed `response` row and its bubble is dropped. A finished turn
  keeps one visible bubble -- its final response -- on all three paths (the
  desktop's own turn, the watched transcript, and history), and the older-page
  merge folds the older page's reply so a merged turn still shows one answer.
  Folding reply text does not change the step count. Tests: six narration
  guards in `tests/test_workspace_fold.py`; full suite 724 passed.
- Phone remote-turn fold (decision 0048): watching a turn started on another
  device shows its narration once -- in the fold -- while it streams, replaced in
  place; no reply bubble duplicates the fold tail. A completed turn then arrives
  as history (fold + reply bubble); a stopped/errored turn keeps its partial text
  as the bubble. Phone: `npx tsc --noEmit` exit 0; `npx expo lint` unchanged (10
  pre-existing, none in the edited region). Tests: two guards in
  `tests/test_mobile_live_turn.py`; full suite 726 passed.
- Watched-turn bubble (decision 0049): a turn started on another surface and
  watched on the desktop replaces its narration in place. The snapshot's `stream`
  is only the trailing text part; the adopted bubble draws `stream` while running
  and `reply` when finished, and earlier parts fold into the body as `answerCard`
  rows (the trailing part is left out of the body). Tests: a `stream` guard in
  `tests/test_live_turn.py` and two adopted-path guards in
  `tests/test_workspace_fold.py`; desktop page `node --check` exit 0; full suite
  729 passed.
- Phone tail (decision 0050): a watched turn's fold tail replaces its narration
  in place instead of appending every part. `TurnProgress` reads `turn.stream`
  and falls back to `turn.text` only when the snapshot has no parts, so the empty
  `stream` during a tool call shows nothing rather than the joined `text`. Phone:
  `npx tsc --noEmit` exit 0; `npx expo lint` unchanged (10 pre-existing, none near
  the edit). Tests: a guard in `tests/test_mobile_live_turn.py`; full suite 730
  passed.
- Narration persists (decision 0051): the in-place narration stays on screen
  across a tool or thought and is replaced only when the next text part arrives.
  `stream` is the latest text block; the adopted body drops that block; the
  desktop live path folds only on the next `liveTextStart`; the pyclaw path marks
  the part done and folds on the next `appendText`; the phone `step()` keeps its
  tail. Phone: `npx tsc --noEmit` exit 0; `npx expo lint` unchanged (10
  pre-existing, none near the edit). Desktop page `node --check` exit 0. Tests:
  `tests/test_live_turn.py` (persists through a tool), `tests/test_workspace_fold.py`
  (boundaries mark done; adopted drops the latest block; live transcript
  persists), `tests/test_mobile_live_turn.py` (step keeps the local narration);
  full suite 731 passed.
- Phone on device (needs a rebuild for `expo-clipboard`): send a code turn →
  the fold shows one white-`Freeda` header with `code mode`; while it runs the
  lead describes the step in flight (`Reasoning`, `Reading a file`, ...) and its
  status dot pulses (red on error); the answer bubble appears full-width with the
  final reply; the finished fold reads `Thought for Ns` (or `Completed` when the
  duration is unknown) with a steady green dot, and `N steps • mobile` at the far
  right by the chevron; the metadata row shows `model • time • Copy` only once
  the reply exists.
- Expanding the fold walks the turn's parts: a `Response` foldable wraps the
  `Thought` foldables before it, each tool/notice row sits between, and every one
  opens on tap. After the turn ends they are all still there in the turn's fold —
  and after a reload too, since history carries the ordered `blocks`.
- A turn live on another device shows an icon-only takeover button at the
  bottom-right; it disappears as soon as the turn ends.
- A finished turn appears **once** — never both as a local fold and a recovered
  snapshot, and never twice after history loads.
- Expanding the fold lists one row per step (`Ran shell`) with its output hidden
  behind a second tap; nothing is shown before the first tap.
- The jump control is a round icon; its ring pulses only while a turn is live,
  not while merely scrolled up.
- Every turn — live, recovered, history, chat modes — shows the fold with a
  single portrait at its start; no reply bubble repeats the avatar.
- Prompt with an image → thumbnails under the bubble, never the raw
  `<attachments>` block; history turns show the same.
- Mode pills overflow → the bar scrolls horizontally, gear stays pinned.
- Scroll up mid-turn → the pill appears and glows; press → lands on the latest.
- Enter a long chat → lands on the newest turn, not the top.
- Two-device (after Phase 1–2): start a code turn on the desktop, open the same
  session on the phone → same event count; a turn in A does not appear in B.

## 10. Open questions

1. History event count should match the live count — store an authoritative count
   on the log row, or accept the tool-only count for history?
2. When another session is live, badge the chat row, toast, or nothing?
   Recommendation: badge, no toast.
3. Backfill `reasoning_store` into journals, or read both shapes for a release?
   Recommendation: read both, backfill offline.
4. Cross-surface stop: route to the owner process (authoritative) or a shared
   cancel token the owner polls? Recommendation: an IPC to the owner.

## 11. Mobile completed responses: page rendering, provenance and actions (0126)

Implemented on 2026-11-30 in the mobile app and bridge:

- Assistant final responses render as formatted page content after the turn
  fold. They no longer use the chat bubble surface. User prompts and error
  notices retain their separate styles. HTML response markup continues through
  the existing WebView formatter, now with a transparent surface; plain text
  uses a readable response style.
- The response footer displays the model, response completion time, and output
  tokens per second when available. A rate derived from the displayed response
  and the user/assistant timestamps is explicitly labeled `est.`. Missing
  timestamps do not produce a made-up time or speed.
- Each completed reply has Helpful, Not helpful, Copy, and Share actions. Copy
  changes to a checkmark confirmation. Share opens the native platform share
  sheet with the response text. Ratings load from and save to the shared
  content-free feedback store, so the selection survives a history reload.
- `mobile_bridge.chat_history()` joins `usage_metrics.turns()` to assistant
  responses by the current mode's session id and nearest response timestamp,
  consuming a ledger row at most once. The response time comes from the
  transcript event timestamp. Code mode keeps its canonical turn timestamp;
  regular chat history now forwards its event timestamp too.
- `response.feedback.save` and `response.feedback.get` expose the existing
  `response_feedback` store to the phone. The feedback identifier contains a
  session and mode, response timestamp, and digest of the answer. Feedback rows
  contain no response, prompt, or attachment text.
- A local completed turn refreshes history to prefer stored model/rate metadata
  over temporary UI state. Older turns without usage records show an estimated
  rate only when the response timestamp and previous prompt timestamp support
  the calculation.

Verification record: decision 0126 and the 2026-11-30 entry in
`docs/CHANGELOG.md`. Focused Python tests cover ledger matching, estimation,
serialization, and feedback privacy. TypeScript and Expo lint are run for the
mobile package. The app has not been restarted or rendered on a device as part
of this source change; live behavior remains UNKNOWN until the bridge is
restarted and the updated mobile bundle is opened.

## 12. Mobile user-prompt actions (0127)

- Each user prompt has Copy and Edit controls below its bubble. Copy writes the
  visible authored text to the clipboard and briefly displays a checkmark.
- Edit loads that prompt into the composer and focuses the input. It does not
  submit the prompt or rewrite history.
- The actions are present for transcript history and the separately recovered
  live-turn prompt. Attachment chips retain their existing behavior.
- Static regression checks cover the copy handler, composer edit/focus path,
  and both prompt rendering paths. Device spacing and touch behavior remain
  UNKNOWN until the mobile app is reloaded on a device.

## 13. Mobile recovery and question cards (0128)

- Keep the mobile transcript aligned with the improved workspace: a blue glass
  user prompt, a clearly outlined turn fold, a bright progress tail, and nested
  event/thought/response folds above the page-style final answer.
- Refresh the exact session carried by a recovered turn. A locally started
  turn without a session id asks the bridge to resolve the current mode's
  session; do not substitute the chat-list filename, which is not a reliable
  live-journal key for code mode.
- Show refresh failure or an empty status result inside the recovery card so a
  tap has a visible outcome. Refresh updates the matching local snapshot, and
  Retry/Continue remain gated by the existing recovery policy.
- Keep the OpenCode user turn append call compatible with older
  `code_backend.append_turn` signatures. Newer backends attach captured system
  and injected prompt details through `set_prompt_details` after appending.
- Mobile approval cards render structured fields from `ApprovalRequest.fields`
  in a scrollable blue glass card. Required fields gate submission; text,
  single-choice and multi-choice answers pass through `approval.resolve` and
  the relay to `ApprovalDecision.answers`. A failed answer leaves the card open
  and displays the error so it can be retried.
- Verification is pending: check TypeScript and Expo lint, then validate on a
  phone that code-mode failure recovery refreshes, and that approval and
  question cards can be answered with a short keyboard-visible viewport.

## 14. Mobile history uses the complete turn journal (0129)

- Rebuild the mobile turn fold from the per-session journal for every mode, not
  only from the canonical transcript row. Pair a journal entry with a user and
  assistant transcript pair using the authored prompt after removing injected
  context and attachment markup.
- Preserve the original journal order for narration, each reasoning segment,
  tool start/result, route/model changes, notices, and all other non-response
  events. Each entry remains its own collapsed row or Response/Thought fold.
- Keep the final completed response in the formatted page below the turn fold;
  retain earlier narration in the fold. For failed/stopped turns, keep streamed
  text inside the fold and keep the failure in the response/error presentation.
- The history reader must not mutate the journal. It must scope finish records
  by turn id and ignore later turn-start headers while rebuilding older turns.
- Tests cover both code mode and regular chat mode, including a delayed finish
  that lands after a later turn begins. Device visual verification remains
  pending.

## 15. Mobile history recovery uses journal identity (0137)

- A backfilled history turn carries the durable `id`, `session`, and recovery
  state from `live_turn` through `mobile_bridge._merge_journal_turn()` into
  `HistoryTurn` (`mobile_bridge.py:641-662`; `gateway.ts:53-74`). A
  timestamp-derived UI identity is not a recovery id.
- Mobile recovery controls are available only when the history turn id matches
  `chat.live`'s current saved turn id (`index.tsx:168-175, 2227-2230`). The
  action sends the session represented by the history page (`index.tsx:1882-1898`); the bridge still checks turn identity, stopped status,
  and whether any turn remains active.
- A successful status check must merge the returned snapshot into the same
  `messages[].turn` object rendered by `TurnProgress`, as well as the live
  snapshot state. Otherwise the mobile card retains its old cleanup/actions.
- Turns without a durable journal id and failures superseded by a newer saved
  turn remain readable history but do not offer recovery actions.
- Verification and incident details: incident 013, decision 0137, and the
  2026-12-02 entry in `docs/CHANGELOG.md`.


## 16. Recovery status survives polling and history reloads (0138)

- A status check is a state change for the saved failed turn. Persist it as an
  append-only `recovery_status` journal record keyed to that turn id; do not
  mutate or replace the original finish event (`live_turn.py:177-208, 1021-1055`).
- The journal fold applies the latest recovery-status event after the finish
  event. `snapshot()` and `session_history()` therefore return consistent
  recovery metadata to both live polling and transcript reconstruction.
- Before returning a live error snapshot, recompute eligibility from the
  session's current saved turn and active-work state. A superseded turn loses
  its stopped confirmation; Continue/Retry still require host-side validation.
- Regression coverage recreates failure-time `cleanup=unknown`, checks the
  status, polls repeatedly, and rebuilds the history turn from the journal.
  See incident 014 and decision 0138.
