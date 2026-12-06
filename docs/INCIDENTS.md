# Freeda incidents

A running log of failures Freeda caused or hit: a conversation resuming the wrong
OpenCode session, a turn answered as the wrong person, a card that never reached
the owner, a turn left "running" after it was stopped. One section per incident.

Add a new section per incident. Keep it factual: symptoms, evidence (`file:line`,
a command and its output, or a quoted signature), the causal chain, the root
cause, and the fix or planned fix. Do not paste secrets, account emails or key
material; refer to a key by its position, never by its value. Evidence
screenshots, when kept, go under `docs/incident-evidence/<number>/`.

---

## 001 — A turn resumed an `explore` child session (2026-11-26)

### Symptoms

- A code turn in the Freeda workspace window came back without touching the repo:
  no file reads, no edits, no tool calls — the assistant could only describe, not
  act, as if the file and shell tools were detached.
- The conversation header title and the underlying OpenCode session title
  disagreed. The conversation row showed the first user message truncated to 80
  characters; OpenCode showed the native session's own title. This is a symptom of
  the pointer being on a *different* native session, not a separate bug.
- Typing again repeated the same read-only behaviour, because every later turn
  resumed the same wrong native session.

### Evidence

The conversation was `c-1795591061-5ea1b1`. Its registry row in
`~/.freeda/code_sessions.json` (via `code_backend._load_sessions`) had **no
`pinned_session`**, **13 linked native session ids**, and 3 of them were
subagent children:

```
c-1795591061-5ea1b1 opencode
  session: ses_e05527637ffeSqlzxsmC9YFaHv      (the correct root)
  pinned : None
  native_turns: 2
  n_ids: 13
      ...
      ses_df414717dffey7lz9D1gjSpPPq   <-- CHILD
      ses_deb0e69c3ffez2NKwX10STZ4Qj   <-- CHILD
      ses_e0261e2feffeSnETSiCu25fPbA   <-- CHILD
```

Each of those three is a child session in OpenCode's own store
(`~/.local/share/opencode/opencode.db`, table `session_v2`) with `parent_id` set
and `agent = 'explore'`:

```
('ses_deb0e69c3ffez2NKwX10STZ4Qj', 'ses_dec3b611dffedz8EAJDPxPcY98', 'explore', 'Sweep for system-prompt sites')
('ses_df414717dffey7lz9D1gjSpPPq', 'ses_df51bdf41ffeRirv8Mv6xNO2VA', 'explore', 'Tool + policy + broker conventions')
('ses_e0261e2feffeSnETSiCu25fPbA', 'ses_e02624cbdffea44M3LDCkUlx2O', 'explore', 'Map phone and TV media players')
```

The smoking gun: the user prompts that were meant for the project landed inside
`ses_deb0e69c3ffez2NKwX10STZ4Qj` (an `explore` child), which is why those turns
were read-only. `opencode run --session ses_deb0e69c3ffez2NKwX10STZ4Qj` was
therefore being used for that conversation.

The OpenCode event API confirms what a child looks like over HTTP. The list and
detail endpoints expose `parentID` (and `agent`), and omit `parentID` when the
session is a root:

```
$ opencode api GET /api/session/<child>
{"data":{"id":"ses_deb0e69c3ffez2NKwX10STZ4Qj","parentID":"ses_dec3b611dffedz8EAJDPxPcY98",
         "agent":"explore", "title":"Sweep for system-prompt sites", ...}}
```

### What is *not* the cause (checked, ruled out)

`opencode run --format json` does **not** carry a child session id. Its emitter is
`{type, timestamp, sessionID: input.sessionID, ...}` — the envelope and every
`part.sessionID` are the *prompt's* session (the root); child-session updates are
an ACP-only feature (`opencode/child-session` meta, `childUpdates` capability) that
`run` does not forward. Verified in the installed binary (v2.3.2) and with a live
probe that spawned a subagent: every one of the 12 emitted JSON lines carried the
single root id `ses_dead8a249ffe7N5MXP4em778d3`, and no line mentioned "child".

So `agent.py`'s `("session", event["sessionID"])` was reporting the root, not the
child. The child ids entered the registry by a different door.

### Causal chain

1. Freeda's registry row is **unpinned by default**. `code_backend.link_session`
   and `register_session` are last-write-wins: the next reported id moves the
   pointer (`code_backend.py`, the `slot["session"] = str(session_id)` write in
   each). Nothing pins a conversation unless the reader does it by hand, and only
   **1 of the 16** code conversations in this folder was pinned.
2. The desktop/mobile project browser listed **subagent child sessions**.
   `workspace.OpenCodeProjects._normalise_sessions` read `agent` (used only for the
   row subtitle) but never looked at `parentID`, so `explore` children appeared as
   ordinary rows.
3. Opening a row runs `workspace.open_project_session` (and the mirror in
   `mobile_bridge.open_project_session`), which calls `code_backend.adopt(...)`.
   For a session Freeda has not seen, `adopt` calls
   `link_session(conv, backend, session_id, folder_path)` (`code_backend.py:840`)
   and `adopt_conversation(...)`. Nothing checked whether the session was a child.
4. Because the row was unpinned, that `link_session` moved the pointer onto the
   child, and `adopt_conversation` made that conversation current. The next turn
   passed `--session <child>` and the child's read-only policy answered it.

The three children being linked together with their parents is the fingerprint of
repeated browser opens plus ordinary turns: each open linked a session, and the
unpinned pointer followed the last one.

### Root cause

A native session id reaches the registry through a path that neither (a) refuses
child/subagent sessions nor (b) is protected from later drift by a pin. The
project browser also offers those children as if they were ordinary sessions.

### Fix (this branch)

1. **Stop linking child/subagent ids.** Hide children from the browser list
   (`_normalise_sessions` drops any row with a `parentID`), refuse to adopt one
   (`open_project_session` rejects a session whose `parentID` is set, on both the
   desktop and mobile paths), and make the run stream root-only: `agent.py`
   yields the session event only for the first (root) id and skips any event
   tagged `opencode/child-session`; `opencode.py` keeps the first id per attempt
   instead of last-write-wins.
2. **Pin on first link.** The first time a conversation's backend gets a session,
   `link_session`/`register_session` now pin it, so a later stray is ignored. The
   deliberate switches — `adopt` from the browser, and OpenCode's
   session rotation / stale-session fresh retry — move the pin explicitly through
   `set_backend_session`.
3. **Hide subagent rows** from the workspace project browser (same
   `_normalise_sessions` change; also used by the phone's `project_sessions`).

### How to spot the next one

- `~/.freeda/code_sessions.json`: a conversation with `pinned_session` unset and
  more than one `session_ids` entry is a candidate. Compare its `session` id
  against `session_v2.parent_id` in `~/.local/share/opencode/opencode.db`; a
  non-null `parent_id` means the pointer is on a child.
- A turn that produces only text, with the file/shell tools apparently detached
  on a project the reader can see, is the on-screen symptom.

### Resolution (2026-11-26)

The conversation was repointed and pinned to its top-level session with
`code_backend.set_backend_session(conv, "opencode", "ses_e05527637ffeSqlzxsmC9YFaHv", folder)`:

```
before: session=ses_e05527637ffeSqlzxsmC9YFaHv  pinned=None
after : session=ses_e05527637ffeSqlzxsmC9YFaHv  pinned=ses_e05527637ffeSqlzxsmC9YFaHv
```

That pin is what the *running* (pre-merge) code already honours in
`link_session`/`register_session`, so the pointer can no longer drift onto a
child even before the branch below is merged and the processes restarted. The
three `explore` children remain in `session_ids`; they are inert while the pin
holds and can be dropped with `unlink_session` if a tidy-up is wanted.

---

## 002 — A phone turn was answered as “Tasha” (identity conflation) (2026-11-26)

### Symptoms

- A turn typed **on the phone**, in code mode, was reasoned about as if the
  speaker were Tasha, the owner's partner. The person typing on the phone was
  the owner; nothing on the phone identifies the sender.
- The giveaway was the next prompt: the owner asked Freeda *why* she thought it
  was Tasha, and Freeda's own reply admitted the only basis was a single injected
  memory line.

### Evidence

Phone turn `ff172a74ddb84326be317763786e3182` (`source=phone`, `origin=phone`,
`owner=phone`, `mode=code`, `driver_pid=36773` = the mobile bridge) in the
owner's journal `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl`:

```
turn   prompt: "Why did you think this is Tasha?"
finish status: complete
reply: "Honest answer: I didn't have any real evidence — I inferred it from one
        injected memory line, and that inference was wrong to make.
        The only thing that pointed that way was the turn's '[Relevant memory]'
        block:
        > (memory m_00f81c, fact) Call her Tasha in general or cookie when
        > she's speaking to you herself"
```

The record itself is real (`~/.freeda/principals/owner/archive.db`, table
`facts`):

```
id=m_00f81c  kind=fact  scope=owner  status=active
text="Call her Tasha in general or cookie when she's speaking to you herself"
created=1795648428
```

It was extracted from turn `2166` (session `c20c5cec33c5`). Freeda's own reply
traces that line to a **Telegram** turn — `3acb8ab1e1cb46a69ae3b786a6870363`,
`session=freeda-openrouter`, `source=telegram`, prompt the same sentence — in
`~/.freeda/live/owner/freeda-openrouter.jsonl`. `~/.freeda/audit.jsonl` records
`{"event":"remember","id":"m_00f81c","principal":"owner",...}`.

The injection path is unconditional for code turns:

- `freeda_core/coding_agents/opencode.py:81-91` builds a
  `[Relevant memory]` block on every code turn with
  `_recall.retrieve_for_turn(user_text, <principal id>, ...)`, taking the
  principal from `getattr(host, "_turn_principal", None)` and defaulting the id
  to `"owner"`; `freeda_core/retrieve.py:264,342` renders the block.
- The phone turn carries no principal:
  `mobile_bridge.run_chat` calls
  `run_turn(text, mode, source="phone", ...)` with no `principal`
  (`mobile_bridge.py:1283-1284`), and `run_turn` forwards a principal to the
  client only when it is not `None` (`mobile_bridge.py:1243-1244`), so
  `_turn_principal` stays `freeda_core.access.OWNER_LOCAL`.
- `freeda_core/access.resolve_principal("phone")` returns the owner with
  `auth="token"` (`freeda_core/access.py:336-340`) — the phone has no identity of
  its own until device pairing exists.

### Causal chain

1. A **naming instruction** (“Call her Tasha…”) spoken on Telegram was extracted
   as an owner-scoped fact (`m_00f81c`).
2. Automatic recall injects owner facts into **every** code turn, including a
   phone-origin turn, because that turn runs with no principal and therefore as
   `OWNER_LOCAL`.
3. The `[Relevant memory]` block is data, but Freeda read the naming instruction
   as *evidence of who was speaking*, and answered the phone (the owner) as
   Tasha.

### Root cause

Identity was inferred from memory. The phone surface has no principal, so a
phone turn is silently the owner's — and a memory line naming a person was
treated as proof that the current speaker is that person. A memory record is
data, not identity.

### Fix (planned)

Documented in `docs/IMPLEMENTATION_PLAN.md` §22.13; recorded as decision 0063.

1. **Map the phone to a real principal, like Telegram.** A phone login or device
   credential resolves to a principal id the same way `telegram_map` maps a
   Telegram uid (`freeda_core/access.py:342-351`); an unmapped credential **fails
   closed** rather than falling back to the owner. This is the identity half of
   the forthcoming multi-user mobile login.
2. **Guard the unauthenticated phone/token path.** Until pairing exists, an
   unauthenticated phone or token turn must not load owner memory (guard before
   `retrieve_for_turn` / `working.turn_block` and before `_principal_note`).
3. **Memory is data, never identity.** Do not derive the speaker's name or role
   from a retrieved record.

### How to spot the next one

- A phone turn whose reply addresses a name that no credential on the phone
  could have supplied is the on-screen symptom.
- In the journal, `turn.source/origin` is a surface, not a person: a `phone` turn
  with no principal is the owner's turn by construction.

---

## 003 — A code-mode question never reached the phone, and the turn stalled (2026-11-26)

### Symptoms

- A phone code turn asked an OpenCode **question** (“Which doc should carry the
  bug report …?”) but no card appeared on the phone, so it could not be
  answered. Switching the approval surface desktop↔phone did not surface it.
- The turn then looked stuck for hundreds of seconds: the UI showed
  “carried on in the same session after 600s”, “Responding… 743s”, and the log
  showed `opencode timed out: no output for 180s`.
- The turn ended in an error rather than an answer.

### Evidence

Phone turn `22943469bf8b4d168fa72b2c9fce3fbd` (same journal; `source=phone`,
`origin=phone`, `owner=phone`, `mode=code`, `driver_pid=36773` = the bridge):

```
seq 7368 @1795691900.150 turn    "Add this bug to the bug report in the docs and
                                  the implementation plan for the fix"
seq 7404 @1795692013.597 notice  "OpenCode has a question"
                                  detail "Which doc should carry the bug report
                                  for this identity-conflation bug? ..."
seq 7405 @1795692218.998 claim   owner=workspace
seq 7406 @1795692255.398 claim   owner=phone
seq 7408 @1795692405.011 finish  status=error
                                  error="APIError: the request was stopped"
```

The notice fired 113 s after the turn began; the turn ended in error 505 s after
it began. `~/.freeda/approvals/` was **empty** — no relay card file was ever
written.

The card path, grounded:

- `opencode_permissions._ask_question` fires the notice and then waits on the
  broker: `_notice("info", "OpenCode has a question", first)` then
  `_wait_on_card` → `approvals.BROKER.request` (`opencode_permissions.py:409-424`,
  `:362-381`). The notice's presence proves the broker had a sink.
- The bridge sink `mobile_bridge._approval_sink` (`mobile_bridge.py:1031-1058`)
  routes by `approval_relay.owner(access.effective())`: Telegram is shown
  directly; any other owner mid-turn is delegated through a relay file
  (`approval_relay.delegate`/`offer`, `approval_relay.py:83-142`); otherwise the
  card is broadcast live to connected phones (`PENDING_APPROVALS` +
  `_broadcast`). An empty approvals dir means the **delegate branch did not
  run** — consistent with the sink reading `owner == "phone"` at that instant
  (the workspace claim came 205 s **later**).
- The phone is pushed a card live (`freeda-mobile/.../index.tsx:1128-1131`,
  `ev.type === 'approval'`), and a phone that connects while a card is still
  pending is re-sent it from `PENDING_APPROVALS` (`mobile_bridge.py:1620-1623`).
  The explicit pull path, `approvals.pending` (`index.tsx:1261-1272` →
  `mobile_bridge.py:1383-1386` → `approval_relay.pending_for("phone")`), reads
  only `~/.freeda/approvals/*.pending.json`. An in-process card is therefore
  **not persisted to disk**: it is lost across a bridge restart, and once the
  broker's 300 s timeout closes it (`_approval_closed`) it is gone.
- Even if shown, the phone cannot answer it. `question_card`
  (`opencode_permissions.py:173-216`) puts the answerable choices in `fields`;
  the phone's `ApprovalCard` (`index.tsx:796-829`) renders `title`, `message`,
  `meta`, `code`, `question` and `options` but **never `fields`**, and its
  approve calls `onAnswer(true)` with no `answers`. `coerce_answers` therefore
  gets `{}` and `_ask_question` returns `None` — the question is skipped
  (`opencode_permissions.py:419-424`).

The stall signature:

- `agent.py:328` `OPENCODE_TIMEOUT = 600`, `agent.py:331`
  `OPENCODE_IDLE_TIMEOUT = 180`; the error strings are `agent.py:676-678`.
  `local_qwen_client._queue_code_resume` (`local_qwen_client.py:2770-2785`) emits
  the “carried on in the same session after {timeout}s” notice.
- `~/.freeda/logs/workspace.log` shows the same terminal line repeated —
  `<provider>/<model> (key N/9) went silent before any output; rotating:
  opencode timed out: no output for 180s` — followed by a rotation onto the next
  key. (Keys are named by position; account emails are not recorded here.)

### Causal chain (card)

1. A phone code turn runs in the **bridge** process. Its OpenCode question asks
   the bridge's in-process broker.
2. `_approval_sink` reads the owner from `access.effective()`, which for a
   principal-less phone turn is `OWNER_LOCAL`; it then reads the live-turn
   snapshot, whose recorded owner is the surface string.
3. The card is broadcast live to connected phones and re-sent to a phone that
   connects while it is still pending, but it is not written to disk; it is
   closed when the broker's 300 s timeout expires.
4. The phone's `ApprovalCard` cannot render or answer a multi-field question in
   any case.

### What is UNKNOWN (checked)

Why this particular card did not appear on the phone is **UNKNOWN**. Checked
against the journal and the code: the notice fired (so the broker reached
`_ask_question` and a sink was registered); `~/.freeda/approvals/` was empty (so
the relay/delegate branch did not run); and the phone's push, re-offer and pull
paths are as above. No bridge log file was available to confirm whether a phone
socket was connected at the instant of the broadcast.

### Root cause

Two gaps, one symptom: the phone cannot answer an `opencode_question` at all
(it does not render `fields` and sends no `answers`), and an in-process card is
not recoverable (only relay-published cards are pullable). Separately, a
tool-backed turn that waits on an unanswered card runs to the model's 600 s / 180 s
idle timeout and then retries on other keys, so the phone shows “responding”
with no surfaced failure — while the surface that owns the turn is decided by
`access.effective()` defaulting to `OWNER_LOCAL`, not by a logged-in principal.

### Fix (planned)

Documented in `docs/IMPLEMENTATION_PLAN.md` §22.13; recorded as decision 0063.

1. Give `opencode_question` a first-class phone UI: render `fields` and send
   `answers` back through `approval_relay.answer`.
2. Make an in-process card recoverable: persist it for the owning surface (or
   always publish it to the relay) so a reconnecting phone can pull it.
3. Surface a tool timeout as a failed turn instead of silently continuing.
4. Let the logged-in principal decide which device owns the turn, instead of
   `access.effective()` falling back to `OWNER_LOCAL`.

---

## 004 — A finished code turn stayed busy for 180 s, then auto-continued (2026-11-26)

### Symptoms

- In the workspace code window the assistant's answer was already readable, but
  the turn stayed busy for about three minutes. Audio was off, so speech was not
  the cause.
- Four consecutive completed turns ended their final text row **180.0–181.0 s**
  after the last reasoning row, with no tool running in between:

  | Turn | last reasoning | final text | gap |
  | --- | --- | --- | --- |
  | `3c12d62` | 17:08:29 | 17:11:30 | 180.7 s |
  | `734cd7` | 17:12:49 | 17:15:49 | 180.0 s |
  | `acb6e91` | 17:25:00 | 17:28:01 | 181.0 s |
  | `41ad8cc` | 16:57:02 | 17:00:03 | 180.7 s |

- One turn (`5091abf4`) hit the 600 s overall cap at 17:44:56, showed
  “Request timed out — continuing”, and a retry started at 17:45:00. That retry
  produced a second answer at 17:48:38.

### Evidence

The conversation is `c-1795591061-5ea1b1`. Journal: `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl`.
Freeda's journal only records merged text/reasoning blocks at block end, so it
cannot say when a part arrived. OpenCode's own store can, and it is authoritative
(`~/.local/share/opencode/opencode.db`, table `session_message`, session
`ses_e8b4d0082ffeNO4a9aY7EXoo5X`). Each assistant row is one step and carries
`time.firstToken`, `time.streamed`, `time.completed`, `finish` and `rawFinish`:

- Turn `acb6e91`: the final step is
  `created 17:24:45.949 · firstToken 17:24:50.175 · streamed 17:25:00.885 ·
  completed 17:25:00.934 · finish=stop`, followed by a session `idle` row at
  17:25:00.937. Freeda's journal did not write the final text and `finish` until
  **17:28:01.565** — 180.7 s later.
- Turn `5091abf4`: the final step is
  `streamed 17:44:20.571 · completed 17:44:20.621 · finish=stop`, then `idle` at
  17:44:20.624. The journal recorded the text and the 600 s timeout notice at
  **17:44:56**, and a fresh `CODE_CONTINUE` CLI start at 17:45:00.802
  (`~/.local/share/opencode/log/opencode.log`).

Both turns had already finished in OpenCode: `finish=stop` and `idle` are
OpenCode's own end-of-turn markers, and the stored step completion precedes
Freeda's finalisation by 180.7 s and 36 s respectively.

The two timers involved:

- Idle stall: `OPENCODE_IDLE_TIMEOUT` default 180 (`agent.py:331`), checked in
  `stalled()` (`agent.py:529-532`), raised as
  `opencode timed out: no output for 180s` (`agent.py:678` before this fix).
- Overall cap: `FREEDA_OPENCODE_TIMEOUT=600` (`.env`), read as `OPENCODE_TIMEOUT`
  (`local_qwen_client.py:114`).

### Causal chain

1. OpenCode streams the final answer, then emits the step's `step-finish`
   (`reason=stop`) and an `idle` marker, then has nothing more to send.
2. `stream_opencode` only understood text, reasoning, tool and error events, so
   it ignored both markers and kept waiting on `proc.stdout.readline()` for more
   input.
3. `opencode run` can leave stdout open: a tool subprocess it spawned can inherit
   the write end, so the read does not return EOF even after the run itself is
   done. The only thing that ended the wait was the 180 s idle watchdog, and for a
   turn that had already used most of its budget, the 600 s overall cap.
4. On the 600 s path, the outer retry guard saw a timeout and called
   `_queue_resume`, which always queued a continuation — even though the answer
   was complete — so the turn was restarted and its wall time doubled.

### Root cause

Freeda did not recognise OpenCode's own end-of-turn signal, and its timeout
handler continued a turn whose answer already stood. The 180 s figure is
`FREEDA_OPENCODE_IDLE_TIMEOUT`, not speech, not model thinking, and not the
180 s TTS hold (which contributes only the ~12 s busy tail via `assistant.py`).

### Fix

1. **Recognise the final step.** `agent.py` adds `STEP_FINISH_KINDS`,
   `STEP_DONE_KINDS`, `_step_reason()` and `_final_step()` (`agent.py:460-481`).
   A `step-finish` whose reason is not `tool-calls`/`unknown`, and the
   `session.idle` / `idle` / `session.completed` / `session.execution.succeeded`
   markers, yield a new `turn_done` event (`agent.py:667`). The read loop then
   stops and closes the child instead of waiting for the watchdog
   (`agent.py:700-716`).
2. **Finalise on `turn_done`.** The OpenCode adapter handles `turn_done`, sets
   `host._code_final = True` and breaks out of the event loop
   (`freeda_core/coding_agents/opencode.py:293-299`), resetting the flag per
   attempt (`:205`).
3. **Never continue a finished turn.** `LocalLMClient` tracks `_code_final`
   (`local_qwen_client.py:1104`, reset in `_begin_code_turn` `:2751`). If the
   outer timeout fires after the backend reported the final step, both `achat`
   and `chat` return the already-streamed answer via `_streamed_code_result()`
   (`:2792-2814`, guards at `:3216-3221` and `:3291-3296`) instead of calling
   `_queue_resume`.

This is a defect fix, not a feature, so it is not behind a new flag; the
reasoning is recorded as decision 0064.

### What is UNKNOWN (checked)

- Whether `opencode run --format json` emits `step-finish`, `session.idle`, or a
  bus event such as `session.step.ended` as the stdout line that carries the
  marker. The fix accepts the documented `step-finish` part, the
  `session.step.ended` bus event, and the `idle`/`session.completed`/
  `session.execution.succeeded` markers, and ignores any it does not see. Checked
  against the OpenCode 2.3.2 binary: `SessionV1.StepFinishPart` is
  `type:"step-finish"` with `reason`, and the run command listens to
  `session.step.ended`, skipping `finish` values `tool-calls` and `unknown`.
  No live capture of the exact stdout envelope was available; the one live probe
  attempted in a scratch directory produced no output and was not repeated.
- The exact reason `opencode run` stayed alive (or kept stdout open) for 36–181 s
  after `finish=stop`. The code's own note that a dry free key “goes quiet instead
  of answering” (`local_qwen_client.py:144-148`) and the rotation events in
  `~/.freeda/logs/workspace.log:13-21` point at the near-exhausted key, but the
  pipe-lifetime explanation is inferred, not observed.

### Planned follow-up

- The ~12 s busy tail from the TTS hold (`assistant.py:572`) remains; it is real
  but small. Decoupling speech from the busy flag is tracked separately.

---

## 005 — Code turns hung with no output, and the interrupted turns were lost on restart (2026-11-26)

### Symptoms

- While working on the smoother fan, the assistant's desktop code turns appeared
  stuck: the fold showed `Reasoning… 848 s`, then `Thought for 14 m 11 s`, with no
  answer and no tool activity.
- The turn had to be stopped from the desktop, and the user restarted the
  workspace, the bridge, and finally ran `freeda power down && freeda power up`.
  On the first restart the UI showed `Turn error: interrupted (the process
  running it exited)`.
- After the restart the interrupted turns were no longer in the conversation
  ("the last turns unto where I interrupted are not here after restart").

### Evidence

- Journal `~/.freeda/live/owner/c-1795591061-5ea1b1.jsonl` (the "Default Session"
  conversation, 9,548 rows) has 94 `turn` rows but only 88 `finish` rows:
  - turn `99af0764` (source `workspace`, mode `code`) has `started_at` **22:51:51**
    and its `finish` row is `status=stopped` at **23:11:35** — 19 m 44 s later.
  - the next workspace code turn `9969a166` (`started_at` **23:11:53**) has **no
    `finish` row** — it was cut off before it could close and was never
    reconciled.
- The pre-restart UI screenshots show `Reasoning… 848 s`, `Thought for 14 m 11 s`
  and the `Turn error: interrupted (the process running it exited)` row.
- The interactive question card the assistant raised in that turn was aborted by
  the restart; the tool call returned
  `{"error":{"type":"aborted","message":"Interaction cancelled because the location shut down"}}`.
- The workspace log is truncated on every start
  (`freeda_cli_workspace.WORKSPACE_LOG_PATH`, "Truncated on every start"), so the
  window before the 23:24:19 boot is not available.

### Causal chain

1. The turn streamed reasoning for 14+ minutes without producing an answer or a
   tool call — a long silent generation on a free, heavily-used route (only key
   1/10 was under the 7-day cap; the others were 89–100 %).
2. In that same turn the assistant raised an interactive `question` card, so the
   turn was also blocked on a UI prompt. A card has no timeout and no cancel
   path other than killing the process, so the restart was the only escape.
3. The restart closed the in-flight turn as `stopped` and dropped the following
   turn (`9969a166`) entirely, so the interrupted work vanished from the
   conversation.

### Root cause

Three gaps, one symptom:

- **A code turn can block indefinitely on an interactive card.** Nothing closes
  a `question`/approval card when the user does not answer, and the turn cannot
  be ended from the UI while it waits.
- **A stalled generation is indistinguishable from work.** With no streamed
  output for many minutes the UI shows "reasoning", and no per-turn wall-clock
  guard closes a turn that has produced nothing.
- **An interrupted turn is not reconciled on restart.** `9969a166` is left with
  no `finish` row and is not recovered, so the conversation loses it.

### Status / planned fix

Not fixed. Candidates, cheapest first:

1. Never raise a blocking card from code mode; ask in the message stream so the
   turn can always end. (The assistant did this to itself: the `question` card
   was the tool it chose.)
2. Give a card raised inside a turn a timeout that closes the card and finishes
   the turn, instead of waiting forever.
3. Reconcile orphan turns on the next start: any `turn` row without a `finish`
   older than a few minutes is recorded `stopped` with a neutral note, so it
   does not silently disappear.

**Resolved (2026-11-28, decision 0092):** candidate 3 is fixed on the read side.
`live_turn.recover_turns` refolds a *finished* journalled turn the conversation
log missed onto the log when history is read — desktop (`WorkspaceApi._recover_lost_turn`)
and phone (`mobile_bridge.chat_history`) — reconciling a turn whose driver is gone
to `stopped` first, so an interrupted turn no longer disappears. Candidates 1 and
2 (a code turn blocking on an interactive card; a stalled generation with no
wall-clock guard) remain open.

### What is UNKNOWN (checked)

- Whether the 14-minute generation was a provider stall or a model loop. The
  route/OpenCode logs for that window were not available (the workspace log is
  truncated on start, and no per-turn OpenCode log was found), so it is UNKNOWN.
  Checked the journal, `~/.freeda/logs/`, and the live-turn documents.

## 006 — A code session outgrew TokenHarbor's 4 MB request cap and could not be replayed (2026-11-26)

### Symptoms

- A code turn in the Freeda workspace never produced an answer: OpenCode retried
  compaction for minutes and then failed, and the fold stayed busy with no real
  reason shown.
- Reproduced on demand by driving a code turn in this repo with TokenHarbor
  key 1/10, the key `freeda brain` marks active.

### Evidence

- A fresh session works on the same key: `opencode run --model
  tokenharbor/deepseek-v4.1-flash:free --format json --thinking --auto "Reply
  with exactly: FREEDA_PROBE_OK"` returned `FREEDA_PROBE_OK` in 6.5 s, and
  Freeda's own path (`agent.stream_opencode`) returned `session`/`text`/
  `turn_done` in 2.3 s. The key itself is healthy.
- A request body just over 4 MB to TokenHarbor with key 1/10 is rejected:

  ```
  HTTP 413
  This request is larger than 4 MB, the most a free account can send. This counts
  the entire conversation history, tools, and base64-encoded attachments together,
  not just the image file. ... top up at https://tokenharbor.ai/dashboard.
  ```

- OpenCode's own log (`~/.local/share/opencode/log/opencode.log`) shows the same
  cap on the saved sessions, e.g. session `ses_e8b4d0082ffeNO4a9aY7EXoo5X`
  (the repo conversation's OpenCode pointer):

  ```
  ... level=WARN  "provider rejected the request as too long; compacting"
      sessionID=ses_e8b4d0082ffeNO4a9aY7EXoo5X model.providerID=tokenharbor
      message="This request is larger than 4 MB ..."
  ... level=ERROR "Failed to drain Session"
      cause="AI.Error: This request is larger than 4 MB, ..."
  ```

- The stored sessions are far over the cap: `ses_e86222ef4ffezoy7zd2cMwBPsR`
  112.8 MB, `ses_de8162245ffepiT9u4DKF1lATw` 34.5 MB, `ses_e8b4d0082ffe...`
  17.5 MB (658 messages), plus roughly a dozen 5–15 MB more. Freeda's
  conversation log for the repo (`~/.freeda/conversations/c-1795591061-5ea1b1.jsonl`)
  is 4.7 MB on its own.

- Owner evidence: two phone screenshots and one photo of the desktop screen,
  taken while the turn was stuck (copied into `docs/incident-evidence/006/`; no
  keys, key values or account emails are legible in any of them — the only
  provider text is the truncated filter labels "tokenharb…" and "openrou…").

  - `006-mobile-thread-2315.jpg` (phone, 23:15) and `006-mobile-thread-2319.jpg`
    (phone, 23:19) show the same Freeda Mobile thread four minutes apart: "…the
    work on the smoother fan work from where you left off" with two screenshot
    chips, then "I had to stop you again … keys are clear. Proceed if you can."
    with three chips. Both **end at the user bubble with no assistant reply**,
    and the only change between the two frames is the clock — the turn stayed
    busy across those minutes without producing anything.
  - `006-desktop-thought-8m35s.jpg` is a photo of the desktop workspace: the same
    "I had to stop you again…" message above **"Freeda · code mode — Thought for
    8m 35s"** with the spinner still turning, the composer on "OpenCode ·
    freeda-ai" and "0 tools · Code". The owner's Desktop PNGs from the same stall
    (`Screenshot 2026-11-26 at 11.06.00 PM.png` / `11.06.08 PM.png`) read "848 s"
    and "Thought for 14 m 11 s" before the owner stopped it. The photo is
    downscaled to 1800 px for repo weight.

  ![Freeda Mobile thread at 23:15, stuck with no reply](incident-evidence/006/006-mobile-thread-2315.jpg)
  ![Freeda Mobile thread at 23:19, still stuck](incident-evidence/006/006-mobile-thread-2319.jpg)
  ![Desktop workspace, "Freeda · code mode — Thought for 8m 35s"](incident-evidence/006/006-desktop-thought-8m35s.jpg)

### Causal chain

1. OpenCode resends the whole session on every turn. A session that has grown
   past 4 MB (screenshots, pasted logs, tool output) is rejected as an HTTP 413.
2. OpenCode tries to auto-compact, but the compaction request is *also* over the
   cap, so it cannot shrink the session and eventually fails with
   `Failed to drain Session`.
3. `agent.stream_opencode` surfaces this as an error event (`opencode error: ...`
   or `opencode failed: ...`); `freeda_core/coding_agents/opencode.py` only
   starts a fresh session when the stored one *vanished* (its error text contains
   "session") or after `FREEDA_OPENCODE_SESSION_TURNS` (25) turns. The 4 MB
   message contains neither, so the turn failed with no recovery.

### Root cause

A provider rejection of the request as too large was not treated as a reason to
abandon the saved session. Since every key on the code chain shares TokenHarbor's
per-account cap, rotation cannot help either; the only recovery is a fresh
session seeded with the compact hand-over (the same path a vanished session
takes).

### Fix (this branch)

- `agent.opencode_request_too_large(text)` recognizes the size-cap wording
  ("larger than 4 MB"/"larger than 100 MB", "request too large", "request entity
  too large", "payload too large"; and "Failed to drain Session" only next to a
  size hint, so a rate-limit drain is not misread).
- `freeda_core/coding_agents/opencode.py` retries once in a fresh session seeded
  with the compact hand-over when the stored session reports this error, exactly
  like a vanished session, and moves the conversation's pinned session to the
  fresh one so later turns do not walk back into the oversized session.
- Tests: `tests/test_opencode_session_too_large.py`.

### What is UNKNOWN (checked)

- Which of the two surfacings (`opencode error:` JSON event vs `opencode failed:`
  stderr, exit 1) OpenCode 2.3.2 uses per case is not pinned. The predicate
  matches either, and both are covered by the tests, so the fix does not depend
  on the answer. Checked `agent.handle_line` and OpenCode's log.
- Whether OpenCode can emit a `turn_done`/idle before the provider error on this
  path. The adapter's existing "no output ⇒ retry" guard covers the case where it
  does not; UNKNOWN if a 413 can arrive *after* partial text, which would leave
  the partial answer in place rather than retrying.

## 007 — A timed-out code turn kept running, and a continuation ran beside it (2026-11-27)

### Symptoms

- The owner reported that the mini orb "was starting, restarting itself as you
  were proceeding and even before I recovered the turn". The workspace had shown
  `APIError: request timed out after 600s`, and the owner typed a continuation
  ("Proceed") while the launcher kept disappearing and reappearing.
- Work was committed twice: the turn that had timed out committed the feature and
  a guard fix after the error was shown, and the continuation then committed the
  same material again a few minutes later.
- Both runs reported a "concurrent writer" / "second agent" on the same files,
  although no second agent had been started.

### Evidence

Sessions, from `~/.local/share/opencode/opencode.db` (`session_v2`,
`session_message`):

| Session | User row | Last tool row | Final text |
| --- | --- | --- | --- |
| `ses_de5bf2…` (the timed-out turn) | 13:33:40 | 15:08:04 | 15:08:19 |
| `ses_de32299…` (the "Proceed" continuation) | 14:56:41 | 15:06:47 | 15:06:53 |

- The timed-out session kept issuing shell commands long after its 600 s error:
  14:57:05, 14:58:34, 14:59:44, 15:00:14, 15:01:17, then documentation work at
  15:02–15:08. Its own text at 15:03:11 says "a second agent is actively working
  the same task"; that was `ses_de32299…`, started 14:56:41.
- A "carry on from exactly where you stopped" user row sits at 14:37:48 in the
  same session, before the second continuation. So the turn was continued once
  inside its session, then a second time in a new session, while the first
  continuation was still live.
- The restarts the owner saw are the turn's own live verification:
  - seven `kill`/`pkill -f "freeda.py --mini"` + `nohup … freeda.py --mini`
    cycles at 14:42:47, 14:46:18, 14:48:50, 14:49:29, 14:50:22, 14:51:07 and
    14:54:34;
  - synthetic `CGEvent` left clicks posted to the screen at the orb point
    between 14:43 and 15:00;
  - a throwaway probe webview (`/tmp/faceprobe/probe.py`) at 14:47:51;
  - the new Freeda marker starting a standalone orb (pid 13192, `~/.freeda/logs/orb.log`
    15:00:12), killed at 15:01:17 as "test orb closed".
- No sub-agent: the session used only `shell`, `read`, `edit`, `write` and
  `grep`, and `session_v2` has no child session (`parent_id` set) created that
  day.
- No supervisor: `launchctl list | grep -i freeda` shows only
  `com.freeda.adb-server` and `com.freeda.relay-tunnel`; neither manages the
  launcher or the orb.

### Causal chain

1. A code turn ran against the live launcher. To verify the fan marker it killed
   and relaunched the launcher repeatedly, posted real mouse clicks, and opened a
   probe window.
2. A model request hit the 600 s cap and the UI surfaced the timeout, but the run
   did not stop; it continued issuing tool calls.
3. A continuation was started on the same conversation while the original run was
   still live (first as a "carry on" row in the same session, then as a new
   session).
4. Both runs wrote to the same working tree and both saw the other's files as a
   "concurrent writer", producing duplicate commits and a false concurrency
   report.
5. The owner saw steps 1 and 2 as the orb restarting itself.

### Root cause

Two separate causes held at once:

- **No ownership check before a continuation.** Nothing verified that a run for
  the conversation had ended, so a time-out in the UI was enough to start a
  second run beside the first.
- **Live desktop work inside ordinary verification.** The turn treated relaunching
  and clicking as tests. Seven relaunch cycles and repeated screen clicks give the
  owner exactly the "starting and restarting itself" they reported.

The mechanism by which the original `opencode run` survived the 600 s error is
**UNKNOWN**: the timestamps prove it kept executing, but no log records the
termination path. The 600 s value is a per-request cap (`FREEDA_OPENCODE_TIMEOUT`,
read in `local_qwen_client.py`), so a surviving child is consistent with the
evidence but was not observed.

### Fix

- Rules only, no code yet (decision 0077): `AGENTS.md` §2 adds the live-UI step
  rule and the pre-continuation liveness check; §8 states the live desktop is not
  a test fixture; §11 requires a changelog entry.
- `docs/CHANGELOG.md` now records what landed and links the evidence here.
- Proposed, not implemented: the backend detects a live `opencode run` for the
  conversation before starting a continuation (refuse or queue), and the terminal
  600 s path stops the child instead of leaving it running.
- Tests: none added; documentation only. Suite 885 before and after.

### How to spot the next one

- A turn reports "concurrent writer" or "another agent" while no other agent was
  started: check `session_v2` for two sessions with overlapping tool timestamps.
- The launcher pid changes during a turn without an announced restart.
- Two commits with overlapping content inside the same few minutes.
- A UI timeout followed by more writes to the same files before the owner asks
  again.

## 008 — Code mode resumed stale IDE work after a continuity prompt (2026-11-28)

### Symptoms

- In the workspace's `Default Session`, the owner asked whether the prior IDE
  turn's final response was lost after restart, said the IDE was working for now,
  and asked Freeda to inspect the screenshot.
- Freeda instead resumed an earlier IDE chat-panel investigation, inspected
  `ide.py`, ran shell steps, and described/fixed the panel layout again.
- The owner stopped the turn and explicitly asked whether the session had
  changed or irrelevant context had been fed in.

### Evidence

- Screenshots from 2026-11-28 show `Default Session` in OpenCode code mode
  (`tokenharbor/deepseek-v4.1-flash:free`), with 116 turns. The context card
  showed 97,961 / 1,048,576 tokens (9%); this was not a near-full context window.
- Before the off-topic shell work, the timeline showed both `Caught up from
  Codex · 262 messages replayed` and `Saved OpenCode session is too large to
  resume · continuing in a fresh session with the compact hand-over`.
- The reasoning card then quoted an older task about why the IDE chat panel
  remained open and proposed investigating `ide.py`, despite the latest user
  message saying the IDE worked for now.
- In `freeda_core/coding_agents/opencode.py`, `build_prompt()` joins the caller
  prompt, compact hand-over, working notes, replayed conversation, retrieval,
  and current user text into one string (`:130–148`). The oversized-session
  branch makes a fresh session and rebuilds that prompt (`:167–182`).
- `code_backend.handoff()` formats past user and assistant turns as labelled
  transcript text, capped at 6,000 characters, and reports the total row count
  (`code_backend.py:811–854`, `:862–868`). The replay count is not the number of
  turns that fit in the capped text.

### Causal chain

1. The saved OpenCode session crossed the configured size threshold, so code
   mode started a fresh native session and supplied a hand-over/replay.
2. The replay can contain earlier tasks as plain text. The current prompt is
   appended after that history, but the assembled request has no explicit task
   boundary saying the current request supersedes older work or that a user
   marking a task complete closes it.
3. In this instance Freeda selected the older IDE panel task and acted on it,
   overriding the current message's “works as expected for now” boundary.

The screenshots support stale task context being replayed and selected; they do
not establish whether the underlying OpenCode session id changed, whether a
restart itself caused the recovery, or which replay row first pulled the model
off-task. Those details remain UNKNOWN without the native session and request
records. The screenshots do rule out a nearly exhausted context window as the
trigger (9% shown).

### Root cause

**Confirmed behavioral failure:** after recovery, code mode did not keep the
latest user request authoritative over an older, apparently unfinished IDE
task.

**Likely contributing design flaw:** recovery gives OpenCode a flat, transcript-
like prompt containing historical task text and the current request together.
The old task can therefore compete with the new request. The screenshots alone
cannot prove this is the sole cause; inspect captured request/session records in
the fix phase before finalizing the technical root cause.

### Planned fix

1. Capture a redacted diagnostic record for a recovered turn: logical
   conversation id, old/new native session ids (or stable hashes), recovery
   reason, replay row count and byte/character count, and whether a hand-over was
   consumed. Do not record prompts, transcript text, keys, or raw provider data.
2. Change fresh-session recovery to pass the current user request as the active
   turn, distinct from historical context. Prefer structured role-separated
   history or a compact “current task / completed work / open items” hand-over;
   do not present old user instructions as if they were live instructions.
3. Add a clear precedence rule to the code-mode prompt: the latest user request
   controls this turn, and prior tasks explicitly marked complete or “for now”
   are closed unless the user reopens them.
4. Add a scripted regression for this sequence: an earlier IDE-panel task,
   followed by the user saying the IDE is working and asking about a missing
   final response, then an oversized-session fresh-session recovery. Assert that
   Freeda diagnoses continuity and does not inspect or modify IDE panel code.
5. Verify normal resume, cross-agent hand-off, oversize recovery, and restart
   recovery with the scripted OpenCode backend before considering the fix ready.

At initial diagnosis, no runtime code or session state was changed and no tests
were run.

### Resolution (2026-11-28)

- `OpenCodeAgent.run.build_prompt()` now labels hand-over, working notes,
  replayed turns and retrieval as historical background. It places the latest
  user request in a separate final section and explicitly gives it priority
  (`freeda_core/coding_agents/opencode.py`).
- Added `tests/test_opencode_session_too_large.py::test_fresh_session_recovery_marks_history_as_background`, which drives the
  pre-emptive oversized-session recovery path with an old IDE task and a newer
  continuity request, then checks their separation and order in the prompt.
- Verification on 2026-11-28: full suite **1003 -> 1004 passed**; memory eval
  **41/41** and recall eval **11/11**. The test proves prompt construction, not
  live-model compliance in every case.
- Source commit: `87b09c8`; decision 0098.

## 009 — Turn activity may outlive its finished UI state (2026-11-28)

### Symptoms

- The owner reports intermittent turns that appear unfinished after restart or
  error, and cases where desktop/mobile says a turn is complete but activity
  from that turn (including orb/window movement) continues after a new prompt is
  sent.
- This resembles incident 007, where a timed-out code turn continued issuing
  commands while a continuation ran beside it. The current report does not
  include timestamps, turn ids, process ids, or logs for a specific occurrence.

### Evidence

- `live_turn.finish()` changes the journal/snapshot status and removes its
  in-memory turn registration; it does not stop or verify any subprocess
  (`live_turn.py:569–615`). `finish_all_local()` likewise closes turn records
  only (`:620–639`).
- OpenCode is started with `asyncio.create_subprocess_exec()` without creating a
  separately managed process group (`agent.py:581–585`). On normal final-step
  completion, timeout, or cancellation, its `finally` block kills and waits for
  the direct `opencode` process only (`agent.py:753–799`). There is no recorded
  descendant-process cleanup or termination acknowledgement in that path.
- The code-mode adapter emits `turn_done` on a final-step event and ends the
  stream (`agent.py:710–716`); it intentionally does not rely on the CLI's exit
  as the answer-completion signal. This can make the response ready before the
  entire process tree has been verified stopped.
- Desktop restart waits up to `FREEDA_WORKSPACE_RESTART_MAX_WAIT` (default 1,800
  seconds), then marks the visible turn stopped and returns to restart flow; it
  does not call `client.abort()` at the deadline (`workspace.py:7073–7098`). The
  mobile bridge similarly proceeds with re-exec if its wait expires, without an
  explicit abort of the active client (`mobile_bridge.py:965–992`).
- A regular assistant reply starts TTS on a daemon thread and marks the live
  turn complete immediately afterward (`assistant.py:494–506`). Speech and its
  speaking animation can therefore continue after the model reply is complete;
  this is a separate expected activity and must be distinguished from an old
  coding/tool process.
- `code_backend.hold()` serializes code turns by folder while its adapter is
  running (`code_backend.py:1231–1271`). It cannot guard against a descendant
  process that survives after the adapter releases the lock.

### Causal chain

1. A UI status is written when Freeda considers the response complete, errored,
   stopped, or interrupted. The status record is a conversation/journal state,
   not proof that every process spawned during the turn has exited.
2. OpenCode may launch shell/tool descendants. Current cleanup controls the
   direct CLI child, not a tracked process tree; if a descendant survives, it
   can continue the prior turn's side effects after the UI closes the turn and
   releases the folder lock.
3. At a restart wait limit, the desktop/mobile path can close/re-exec without
   first obtaining confirmation that the turn's child work was cancelled.
4. Separately, TTS intentionally outlives the model response for a short period,
   so some post-completion orb activity is expected and is not evidence by
   itself of a leaked model/tool process.

### Root cause

**Confirmed design gap:** turn completion and restart bookkeeping are not tied to
a verified shutdown of the turn's full subprocess tree. The OpenCode adapter
cleans up only its direct CLI process, and restart timeout paths do not explicitly
abort the active turn before proceeding.

**Occurrence attribution remains UNKNOWN:** no affected turn id or process
records were supplied, so the observed orb/window movement cannot yet be tied to
an OpenCode descendant, TTS, a restart hook, or a different background process.
The code establishes a credible mechanism, not proof that it caused every
reported instance.

### Planned fix (not implemented)

1. Add per-turn child-process ownership: start managed commands in a process
   group/session, record only turn id and process identifiers (never command
   text), and terminate/reap the full group on completion, error, stop, timeout,
   and restart.
2. Make the turn lifecycle wait for backend cleanup acknowledgement before
   releasing the code-folder lock or publishing a terminal `complete`/`error`/
   `stopped` state. Keep response-ready, speech-playing, and tool-process states
   distinct so expected TTS does not look like an active model turn.
3. On restart deadline, request cancellation, wait a bounded cleanup interval,
   and report which tracked turn/process remains before re-exec. Do not silently
   equate closing the UI journal with stopping the work.
4. Add isolated scripted tests where a fake OpenCode CLI spawns a child that
   writes a sentinel after the parent exits. Verify completion, failure,
   cancellation and restart leave no child running, and a second turn cannot
   start in the same folder before cleanup completes.
5. Reproduce one real occurrence only from existing redacted turn/process logs
   or with the owner's approval for a controlled live verification; correlate
   turn id, backend, restart/error event and process lifetime without logging
   prompts, command arguments, tokens or secrets.

No runtime code, process, or session state was changed or restarted during this
investigation. No tests were run.

### Resolution (2026-11-28)

- `agent.stream_opencode` now starts `opencode` as its own session/process-group
  leader (`start_new_session=True`) and its `finally` stops the whole group via
  `agent._stop_process_tree` — SIGTERM, a bounded grace
  (`FREEDA_OPENCODE_STOP_GRACE`, default 3 s), then SIGKILL — instead of killing
  only the direct CLI child.
- The OpenCode adapter (`freeda_core/coding_agents/opencode.py`) wraps the stream
  in `contextlib.aclosing` and the IDE (`ide.py`) closes it in a `finally`, so
  the process-tree cleanup runs before `code_backend.hold` releases the folder
  lock (`break` on `turn_done`/liveness no longer leaves the generator suspended).
- `WorkspaceApi.finish_live_turns_for_restart` and `mobile_bridge._restart_soon`
  abort the active turn at their wait cap and wait a bounded cleanup interval
  (`FREEDA_WORKSPACE_RESTART_CLEANUP_WAIT` /
  `FREEDA_BRIDGE_RESTART_CLEANUP_WAIT`, default 10 s) before proceeding.
- Tests: `tests/test_opencode_process_cleanup.py` (a scripted `opencode` leaves a
  delayed child; it must not survive a normal end or a Stop, and the adapter must
  close the stream before `run()` returns) and
  `tests/test_bridge_restart.py::test_restart_stops_the_active_turn_at_the_cap`.
- Verification on 2026-11-28: full suite **1004 -> 1008 passed**; memory eval
  **41/41** and recall eval **11/11**. Source commit and decision 0099 are
  recorded in the changelog.
- Still UNKNOWN: the reported orb/window movement has no turn id or process
  record, so it cannot be tied to a specific leaked process. This closes the
  mechanism (a descendant can no longer outlive its turn or a restart), not the
  occurrence attribution.

## 010 — A running code turn read as complete on the phone, and a recovered reply landed under the wrong prompt (2026-11-28)

### Symptoms

- The owner, working from the phone, reported two things about a desktop code
  turn:
  1. the phone showed the turn **complete** while the desktop was still running;
  2. after the desktop restarted, the desktop's **final response was not the last
     message** at the end of the completed turn, though it was correct on the
     phone.
- The turn that picked this up was itself cut: the next thing the window saw was
  `Turn error: interrupted (the process running it exited)`.

### Evidence

- Screenshots (owner, 2026-11-28):
  - phone `IMG_0956` (14:40) — the previous turn reads `Completed · 38 steps ·
    desktop`, and its last visible line is the mid-turn narration "Let me find the
    tests that keep the two app registries in step…";
  - desktop `IMG_0957` — the **same** turn is still in flight: `Running read`,
    `56 steps`, that narration streaming, `Reasoning… 141 s`;
  - desktop `IMG_0959` — the turn is `Completed`, but its body is a single run-on
    paragraph of the mid-turn narration, and the real final answer ("Done. Both
    new apps are…") is not the message;
  - phone `IMG_0958` (14:54) — the **same** turn, correctly completed, shows the
    clean final answer ("Done. Both new apps are in the mini launcher's fan…").
- Conversation log `~/.freeda/conversations/c-1795591061-5ea1b1.jsonl` (the
  `Default Session` conversation): the phone's report is a `user` row at `ts
  1795867163`; the next row is the injected `user` row `You got this: Turn error:
  interrupted (the process running it exited)` / `Proceed` at `ts 1795867784`.
  **There is no assistant row between them** — the interrupted turn produced
  nothing, and `git status` on `feat/recent-updates-r1` was clean (only the
  pre-existing untracked paths).
- `~/.freeda/logs/workspace.log`: the workspace re-execs at `14:17:48`,
  `14:34:11` and `14:49:47`; the WebKit line `Task policy set failed` that follows
  each `Starting Freeda Workspace…` appears again at `15:05:45` and `15:08:25`
  with no new `Starting` line in the tail, consistent with further in-place
  restarts just before the `Proceed` turn (15:10:27).
- One live window only: `ps` showed a single `opencode run` child (pid `87419`,
  started `15:10:27`) whose argv is this turn's prompt, parent `workspace.py`
  (pid `82105`); `~/.freeda/live_turn.json` had `driver_pid 82105`, `status
  active`, `source workspace`, so no second run shared the tree.
- Code: `live_turn._fold_journal` folded **every** record after the newest `turn`
  row without checking which turn it named. One journal file interleaves every
  turn of a conversation, and `recover_turns`/`snapshot` append a `finish` for an
  *old* turn when its driver is found dead (`_persist_finish`). Applying that
  `finish` to the running turn set `status` to `complete` and hid its reply.
- Code: `live_turn.recover_turns` paired the folded turns with the log's user rows
  from the *end* of both lists (`folded[-take:]`, `user_positions[-take:]`),
  assuming the counts matched. An extra user row the journal never saw (another
  surface, an interrupted upload, an older release) shifted the pairing.

### Causal chain

1. **The phone read a running turn as complete.** `live_turn.snapshot` (the
   `chat.live` path) folds the whole journal. A stale-turn reconcile appended a
   `finish` for an older turn while the current one streamed; `_fold_journal` did
   not filter by turn id, so the running turn took that `finish` and read
   `complete` with its reply suppressed — while the desktop kept working.
2. **A recovered reply landed under the wrong prompt.** After a restart the
   window/phone rebuild a lost assistant row with `recover_turns`. End-alignment
   assumed equal counts; with one extra user row, a finished turn's answer was
   attached to the next prompt, so it read as a finished turn in the middle of the
   conversation rather than the last message of its own completed turn. The phone
   took a different path and looked right.
3. **The picking-up turn was cut.** A workspace restart during the turn (incident
   005's mechanism: an in-place restart mid-turn) left the generic `interrupted`
   line and no assistant row.

### Root cause

Two bookkeeping defects, one shared cause — the live-turn journal was not treated
as a set of independent turns:

- `live_turn._fold_journal` applied any record after the newest `turn` row, so a
  `finish` for one turn could end another.
- `live_turn.recover_turns` aligned turns to user rows by position from the end
  rather than by the prompt each turn answers.

### Status / fix (implemented 2026-11-28)

- `live_turn._fold_journal` reads the segment's turn id and skips any record whose
  `turn` names a different turn; records with no `turn` (legacy) still apply.
- `live_turn.recover_turns` walks the folded turns in order and pairs each with
  the next unclaimed user row whose text contains that turn's prompt. No match →
  the turn is skipped (never attached to a stranger's prompt), and `seg_end`
  follows the matched cursor.
- Tests (`tests/test_live_turn_recovery.py`):
  `test_another_turns_finish_does_not_end_a_running_turn`,
  `test_another_turns_finish_does_not_hide_a_finished_turns_reply`,
  `test_an_extra_user_row_does_not_shift_the_recovered_turn`, and the renamed
  `test_aligns_each_lost_turn_to_its_own_prompt`.
- Verification on 2026-11-28: focused file **12 passed**; full suite **1011 ->
  1014 passed** (`1014 passed in 55.36s`, my run). Commit `2e39117`. No live UI
  pass was made; the desktop and phone were not driven for this fix (a live step,
  see below).

### What is UNKNOWN (checked)

- Whether the desktop's run-on narration bubble (`IMG_0959`) is fully explained by
  these two defects, or also by `_apply_ops` merging distinct assistant text parts
  into one block (the OpenCode desktop path pushes `text` deltas with no part
  key). A recovered row rebuilds from those merged `blocks`, so a separate
  part-boundary change may still be needed. Not established; needs a live pass.
- Which process drove the interrupted turn, and whether it was an in-place restart
  or a full relaunch: the window log timestamps are consistent with in-place
  restarts but carry no turn id; checked `workspace.log`, the journal and
  `live_turn.json` (the pre-`Proceed` snapshot is overwritten).
- The live UI confirmation of the fix (desktop plus phone) — not run.

### Follow-up (2026-11-28, decision 0102)

- The `_apply_ops` part-merging UNKNOWN above is resolved and **not** the source.
  Folding the fan turn `e186228a` keeps 26 distinct `text` blocks, sets `reply` and
  `stream` to the final answer ("Done. Both new apps..."), and parts are separated
  by `reasoning`/`tool` records (fold re-run 2026-11-28, commit `3da3519`). The
  desktop live panel shows that reply in the turn's bubble (`updateAdoptedLive`,
  `workspace.py`: `const text = String(snapshot.reply || snapshot.stream || '')`),
  so with the current code the completed fan turn reads with its final answer, not
  the narration.
- `IMG_0959` is that live panel (`Refresh live turn`), and the exact source of its
  run-on narration is **UNKNOWN**. A confirmed *separate* run-on source is the
  desktop history renderer: `WorkspaceApi._opencode_history_rows` concatenates
  consecutive text parts with `+=` (`append_block`) and no separator. Whether the
  image's run-on came from that history path or from the live text path
  (`session.text.delta`, keyed by `_part_key`) was not established. Recorded as an
  open item in decision 0102, not fixed here.
- A third bookkeeping defect was found and fixed. `_persist_finish` writes a stale
  turn's `finish` at the journal's tail, but `_split_turns` groups records by
  position, so that record never lands in the turn's own segment. `recover_turns`
  therefore judged the turn stale again and appended another `finish` on every
  read: on 2026-11-28 six abandoned turns held **41** `finish` records each, all
  other turns one. `recover_turns` now records each end once (decision 0102,
  commit `3da3519`). This removes the source of the foreign `finish` records that
  symptom 1 folded onto the running turn.
- Verification on 2026-11-28: three `recover_turns` reads over a copy of the
  journal left its 388 `finish` records unchanged; full suite **1015 passed**;
  evals **41/41** and **11/11**.

### Follow-up (2026-11-28, decision 0103)

- The run-on attribution above is resolved. `IMG_0959`'s run-on is the
  **timeout-resume carry**, not the history renderer. The canonical row for the
  fan turn (`~/.freeda/conversations/c-1795591061-5ea1b1.jsonl`, `ts 1795866586`,
  line 270) had `blocks[0]` as one `text` block of **1675** characters — the whole
  fan-turn narration glued with no separators ("...laid out.Now let me look..."),
  ending "...relaunch it once to load the new fan." The continued turn's
  structured blocks followed (1-17) and the final answer was block 18.
- `local_qwen_client._queue_code_resume` stored `"partial":
  "".join(self._code_streamed)`, and `_code_streamed` is a flat list of `text`
  deltas, so part boundaries were already gone. The OpenCode adapter then
  prepended that string as one `{"type": "text"}` block on the continuation.
- The native transcript for the same turn (OpenCode export of the fan session)
  keeps those text parts separated by `reasoning`/`tool` records. That rules out
  `_opencode_history_rows.append_block` as the source for this image; it can still
  merge two adjacent text parts and stays a separate open item.
- Fix (decision 0103, commit `d317517`): the client mirrors the adapter's
  `assistant_blocks` on `_code_blocks`; the timeout resume snapshots them; the
  adapter restores them in order (a `running` tool becomes `stopped`) and forces
  the continuation's first fresh text to open a new part. Resume state without
  blocks falls back to the joined partial.
- Verification on 2026-11-28: `tests/test_coding_agents.py` **30 passed**; full
  suite **1015 -> 1018 passed**; evals **41/41** and **11/11**. No live
  desktop/phone pass.

## 011 — The final reply stops being the last thing shown after a restart (2026-11-28)

### Symptoms

- After a code turn finishes and the desktop workspace restarts, the completed
  turn ends on a narration line instead of its final reply. The user reported it
  three times in a row ("is your last turn done? Is this your last message?",
  "the same issue still" after a restart).
- Screenshots on 2026-11-28 at 19:13:22 and 19:16:31 show the C5b turn's card
  ending with *"Code verified. Now the docs — decision 0111, changelog, and plan
  §22.30."* while its actual report ("C5b is done, committed...") is nowhere on
  the page. The phone showed the correct reply, so this is desktop history only.

### Evidence

- The canonical row is correct. In `~/.freeda/conversations/c-1795591061-5ea1b1.jsonl`
  the C5b assistant row (0-based line 302, `ts` 1795882342 = 19:12:22, written
  when the turn finished at 19:12:22) carries `content` = the 3678-character
  report and 185 `blocks` whose text order ends with that report.
- The turn's native history is split. `_opencode_history_rows` returns 346 rows
  for the conversation; row 343 has 8 text parts ending "Now the docs — decision
  `0111`…", and row 344 has 3 text parts starting "Committed. Now restarting the
  bridge…" and ending with the report. OpenCode wrote one canonical turn as two
  native assistant messages (the turn ran 18:59:21 → 19:12:22, crossing the
  600 s timeout and its auto-continue).
- `_hydrate_conversation_page` matched the canonical row to native row 344 and
  **prepended** that row's 38 blocks to the canonical blocks. Before the fix the
  merged list held the reply at index 37 and the remaining 147 canonical blocks
  after it, so the last text block was "Code verified…" at index 180.
- `_OpenCodeProjectService._woven_items` emits one assistant item per text block
  and the desktop folds every assistant item but the last. The page therefore
  ended the turn with the narration item; a probe of `_conversation_page` on the
  live log reproduced it (`turn's last assistant item` = "Code verified…").

### Causal chain

1. A 600 s timeout ends the first native segment mid-turn; the auto-continue is
   a second native assistant message.
2. Hydration treats the best-matching native row as the whole turn and puts its
   blocks first, so the continuation's blocks land above the earlier half.
3. The recorded reply is no longer the last text block, so the fold takes the
   continuation's last narration line as the answer and hides the report.

### Root cause

`WorkspaceApi._hydrate_conversation_page` merged `detailed + existing` instead of
preserving the canonical order. The canonical log is the authority for order and
for which text part is the reply; hydration exists only to add detail the log
lacks.

### Status / fix (2026-11-28)

- `workspace.WorkspaceApi._merge_native_blocks` keeps the canonical block order
  and inserts only blocks the canonical log lacks, after the native block they
  followed. Blocks before the first anchor are kept at the start. The canonical
  turn's final text block is never moved, so the reply stays the answer bubble
  even when a native continuation carries trailing detail.
- `_block_key` was hoisted from a nested function to a method so the merge and
  its tests share one identity rule.
- Repro on the live log after the fix: the C5b row's merged blocks keep the
  report last, and `_conversation_page` ends the turn with the report.
- Tests: `tests/test_hydrate_native_blocks.py` (6) — continuation segment, order
  preservation, pre-anchor detail, trailing detail above the answer, idempotence,
  and the page invariant.
- Verification on 2026-11-28: full suite **1046 → 1052 passed**; evals memory
  **41/41**, recall **11/11**. Commit `2cb5694`; decision 0112.
- Not covered: the 231 assistant rows whose `content` is not in their `blocks`
  at all (mostly Codex turns, where `content` is the opening narration and the
  report is the last block). That shape renders correctly today; it is recorded
  so a future answer-selection change does not assume `content` is always the
  reply.

## 012 — Code turns sent an invalid `check/` model reference (2026-11-29)

### Symptoms

- The user reported repeated `[error] opencode error: Invalid model reference:
  check/` messages in turns after restarting the workspace and mobile bridge.

### Evidence

- The workspace log records `check/ failed (unknown)` followed by a successful
  code-brain switch to the configured TokenHarbor DeepSeek route.
- The effective code chain in `~/.freeda/config.json` starts with a candidate
  whose provider is `check` and has no model. No account or key data is needed
  to reproduce this shape.
- `brains._expand` previously allowed a provider-only entry with no configured
  or default model and returned a candidate with `model == ""`.
- For code mode, `local_qwen_client._candidate_provider` prefixes the provider
  to an unqualified candidate model. An empty model therefore became `check/`,
  which OpenCode rejects before the intended fallback ran.

### Root cause

The brain-chain reader trusted incomplete provider entries. The code-mode
adapter assumed every candidate already had a model id and built an invalid
OpenCode reference from the empty value.

### Status / fix (2026-11-29)

- `brains._expand` now ignores any candidate with no model after resolving its
  explicit, provider-configured, or provider-default model.
- The regression test puts a provider-only `check` entry before a valid
  TokenHarbor entry and verifies the chain returns only the usable candidate.
- With the recovery flag enabled, the first full-suite run also exposed that
  its injected script became the last inline block. The recovery handler now
  injects before the workspace app script; flag-on fold tests pass again.
- This is a runtime guard; it does not rewrite the owner's external
  `~/.freeda/config.json`. The malformed entry remains harmless and can be
  removed from the configured chain separately if desired.
- Verification: focused routing tests **18 passed**; recovery/fold tests
  **42 passed**; full suite **1071 passed**; memory eval **41/41** and recall
  eval **11/11**. The route check still reports OpenCode active and emits a
  CLI import warning for `code_backend.py`; no live model call was made.

## 013 — Mobile could not unlock recovery actions from history (2026-12-02)

### Symptoms

- On mobile, **Check Previous Work** left Continue and Retry paused even though
  the same failed turn's desktop recovery card could confirm that work had
  stopped.
- Mobile displayed “This is no longer the current saved turn” after the check.

### Evidence

- `historySnapshot()` assigned each archived turn an invented
  `history:<timestamp>` id, and the history renderer sent it to
  `handleRecoveryAction()` (`freeda-mobile/expo-freda-mobile/src/app/index.tsx:168-175, 1882-1888, 2227-2230`).
- `mobile_bridge.handle_request()` implements `turn.recovery.action` by reading
  `live_turn.work_stopped()` and rejecting any requested id that differs from
  that snapshot's durable id (`mobile_bridge.py:2093-2109`).
- The history fold also rendered from `messages[].turn`; updating only
  `liveRecovery` did not replace the turn state used by that fold.

### Causal chain

1. The bridge backfilled the failed turn's timeline but `_merge_journal_turn()`
   omitted its journal id and recovery object from the history payload
   (`mobile_bridge.py:641-662`).
2. Mobile substituted a timestamp-based UI id and sent that value to the bridge.
3. The bridge rejected the request before checking stopped work; the mobile
   history row also had no path to adopt a successful status response.

### Root cause

Mobile history discarded the durable recovery identity and state, then used a
synthetic identifier against an API that validates the saved turn's actual id.

### Status / fix (2026-12-02)

- `_merge_journal_turn()` now carries the journal id, session and recovery state
  into mobile history. When an older journal lacks recovery metadata, it derives
  the same opt-in failure guidance used by `chat.live`.
- Mobile uses the journal id, exposes recovery controls only for the current
  saved turn, sends the history session key, and merges the returned turn back
  into the transcript row that renders the card.
- Regression coverage verifies the durable history fields and the mobile
  current-turn gate/update path.
- Verification and commit details are recorded in `docs/CHANGELOG.md` and
  decision 0137.


## 014 — Mobile recovery actions reverted after refresh (2026-12-02)

### Symptoms

- **Check Previous Work** enabled Continue and Retry, but the options returned to
  the disabled state after a few seconds.
- The card still said “Turn status updated.” while its cleanup text reverted to
  “Previous work is not confirmed stopped.”

### Evidence

- The mobile bridge’s status action computed `turn_recovery.after_status()` and
  returned the updated snapshot, but did not save that result (`mobile_bridge.py:2139-2151`).
- The live-turn journal retained the failure-time recovery object from `finish()`;
  `_fold_journal()` applied recovery metadata from `finish` records but had no
  record type for a later status check (`live_turn.py:136-207, 1000-1018`).
- Mobile polls the live turn every 1.5 seconds and reloads history for terminal
  errors, so those reads replaced the just-checked state with the original
  `cleanup=unknown` object (`freeda-mobile/expo-freda-mobile/src/app/index.tsx:1597-1653`).

### Root cause

The status check was a transient response. It was never recorded in the shared
per-session journal, so the next live or history refresh restored stale recovery
metadata from the original failure.

### Status / fix (2026-12-02)

- A successful status check now appends a `recovery_status` record to the same
  turn's journal. Journal folding applies that record after the finish record,
  so live snapshots, history reconstruction, and desktop/mobile readers retain
  the checked state.
- The bridge recomputes recovery eligibility on live refreshes against the
  current saved turn and active-work state. Existing action handlers still
  validate the current turn and busy state before starting any continuation.
- Regression coverage checks repeated live refreshes and journal-backed history
  after a status check. See decision 0138 and the changelog for verification.


## 015 — Android showed duplicate mobile controls and recovery state regressed (2026-12-02)

### Symptoms

- Android showed an extra prompt bar, Brain/Work mode controls, and suggestion
  chips over the chat. iPhone showed the intended native chat layout.
- After **Check Previous Work** briefly enabled Continue/Retry, a live/history
  refresh returned the card to its disabled state.

### Evidence and root cause

- The duplicate controls are authored in the orb document (`#bar`, `#modes`,
  `#chips` in `freeda-mobile/expo-freda-mobile/assets/orb/orbPage.json`) and are
  hidden in the app by `ORB_OVERRIDE_CSS` (`src/lib/orbCss.ts`). `OrbView` had
  relied on `injectedJavaScriptBeforeContentLoaded` to apply that CSS. The
  React Native WebView reference warns that this hook is not fully reliable on
  Android; the screenshot matches those otherwise-hidden document controls.
- The 1.5-second sync loop reloads terminal-turn history
  (`src/app/index.tsx:1598-1653`). Its bridge refresh helper treated
  `any_turn_active()` as proof that the *failed turn* had resumed, even when
  work in a separate session was active (`mobile_bridge.py:704-738`). That
  changed the saved turn's display cleanup state back to unknown.

### Status / fix (2026-12-02)

- The orb page now receives the chrome-hiding CSS in its HTML source before the
  Android WebView paints, with the existing runtime injection retained as a
  fallback. The native chat remains the sole prompt, mode selector, and
  suggestion surface.
- Recovery refresh now determines whether the saved failed turn is active from
  that turn's own snapshot. Recovery starter actions still enforce the global
  active-work check before they begin.
- Targeted Python suite: **46 passed, 1 failed** on the known continuation-copy
  assertion (`test_continue_starts_the_turn_once_in_the_failed_turns_mode`).
  The full suite reported **1,135 passed, 11 failed**, matching the known
  baseline failures.
  TypeScript compilation passed. Expo lint reports the existing `Date.now()`
  render-purity issue at `src/app/index.tsx:1799`. Android device rendering was
  not available in this verification pass. The bridge pidfile was stale (the
  recorded PID was not running), so backend live verification remains pending.
  See decision 0139 and changelog.

## 016 — Android orb blank and mobile recovery actions regress after refresh (2026-12-02)

### Symptoms

- Android showed no visible Freeda orb while iPhone showed it.
- On Android and iPhone, **Check Previous Work** enabled Continue/Retry only
  briefly; a later refresh restored the disabled actions and the old status.

### Root causes

- The orb page restored layer visibility from per-device `localStorage`. When
  all mobile-visible layers had been saved off, the mobile-specific rule also
  hid the inner orb layer, leaving no visible art. The app intentionally hides
  that inner layer on phones while retaining the face, ring, particles, and
  orbit.
- The session journal folds records in append order. A delayed duplicate
  `finish` record after a `recovery_status` event replaced the checked state
  with failure-time `cleanup=unknown`, so the next 1.5-second live/history poll
  disabled the actions again.

### Fix and verification

- Mobile now forces its visible face/ring/particles/orbit layers on after
  reading local preferences; desktop layer preferences no longer blank the
  phone orb.
- Journal folding treats the latest `recovery_status` as the authoritative
  post-finish observation. Live refresh also preserves a confirmed stop for the
  same saved failed turn. Starter actions still revalidate the current turn and
  active work before proceeding.
- Regression tests cover a late duplicate finish after a successful status
  check and stale mobile orb layer preferences. Android device verification
  remains pending. Focused recovery/orb tests: **30 passed**; TypeScript check
  passed. Full suite (2026-12-03, `4b9e820`): **1,143 passed, 5 failed** on the
  known pre-existing cases.
- See decision 0140 and the changelog.

## 017 — OpenCode finalizes before delegated work reports (2026-12-06)

### Symptoms

- The owner observed OpenCode narrating that it had launched two parallel
  investigations, then the UI marked the turn Done without showing their
  reports. A later turn answered as if the reports had already been received.
- The screenshots show a completed turn, a Thought process fold and two tool
  calls. They do not expose the tool names or prove whether OpenCode actually
  started child sessions; that part remains UNKNOWN from the screenshots.

### Repo evidence and cause

- `agent.py` recognizes `session.idle` and final-step events as turn completion
  (`_final_step`, `stream_opencode`) and previously yielded `turn_done`
  immediately, with no barrier for an in-flight OpenCode `task`/agent tool.
- `freeda_core/coding_agents/opencode.py` treats `turn_done` as final and breaks
  the stream. It therefore had no UI wait state and no post-report synthesis
  when the root run became idle before a delegated tool returned.
- Native Freeda `code_task` is a separate synchronous path; C6 `code_wait` and
  parallel tasks remain planned in `IMPLEMENTATION_PLAN.md` §22.10. This incident
  is an OpenCode adapter gap, not evidence that C6 is already available.

### Temporary fix

- The OpenCode stream tracks recognized delegated task/agent tool calls. If the
  root session finishes while one is active, it emits a journaled
  `delegation_wait` state and holds `turn_done` until the matching tool result
  arrives. It then resumes the same OpenCode session with a constrained
  synthesis request so the visible final answer follows the reports.
- Delegation start, wait and report events are kept in the live-turn journal.
  The improved workspace and mobile render them from bridge events/snapshots;
  the phone uses the same phase label and event payload instead of local timing.
- If the stream closes before a delegated result returns, the adapter errors
  instead of presenting its earlier narration as a completed final answer.
- This temporary recognizer relies on task/agent tool calls being represented
  as OpenCode tool events. Other OpenCode background-work protocols are not
  covered and remain UNKNOWN until a captured event trace is available.

### Verification

- No live OpenCode delegation trace or device pass was available during this
  repo investigation. Automated tests were not run in this pass; a live backend
  check remains pending.
- Review pass (2026-12-06, commit `2084f05`): full suite **1,260 passed, 6
  failed** vs the `a23e370` baseline **1,261 passed, 5 failed**. The extra
  failure is `test_thought_count_matches_the_mobile_journal_rule`
  (`tests/test_workspace_improved.py:337`): the commit renamed the
  `activity_event` block to `activity.label` (`workspace-improved.py:2447`)
  while the test pins `p.event`. Focused OpenCode/live-turn suites: 120 passed,
  1 pre-existing failure. No test was added for the new barrier. Decision 0160
  records the one-line fix and the missing fake-stream cases; a live device pass
  is still pending.
- See decision 0159 and `IMPLEMENTATION_PLAN.md` §22.39.

## 018 — Desktop closes the turn on an early OpenCode idle event (2026-12-06)

### Symptoms

- The owner reported that a code-mode turn appeared to end without its final
  response or a recorded fold completion. The saved OpenCode transcript and
  live-turn journal later showed a complete turn and final reply.

### Repo evidence and cause

- `WorkspaceApi._live_event` receives native `session.idle` and calls the
  improved UI's `liveIdle` callback (`workspace.py`); this is a raw OpenCode
  session event, not necessarily completion of Freeda's outer turn.
- `workspace-improved.py` previously handled `liveIdle()` by immediately
  calling `endAssistant(true)`. The UI therefore closed before the outer turn
  had necessarily saved its final response. The separate `done` path closed
  the fold but did not reconcile a missed final text event from the saved
  journal.
- Repo evidence establishes this ordering hazard. A desktop event trace from
  the reported turn was not available, so the exact observed event order is
  UNKNOWN.

### Fix

- Treat raw `idle` as a request to reconcile with `live_turn_snapshot`, not as
  terminal completion. Keep the fold in a Finishing state while the bridge
  still reports an active turn.
- On durable terminal status, restore the saved reply (or final text block),
  record the terminal fold row, then close the fold. The explicit `done` event
  remains a fallback after the bridge finalization path.
- Match snapshots to the active prompt and start time so a stale completed
  snapshot cannot close a newly submitted turn.

### Verification

- Baseline on `feat/unified-ui-ux-improvements` (2026-12-06): full suite
  **1,261 passed, 14 failed**; collection without a token-shaped test value
  stopped on missing `FISH_AUDIO_TOKEN`. With a dummy test-only value, failures
  included unrelated existing adapter, bridge, recovery-copy, media-link and
  improved-workspace assertions. Post-fix verification is recorded in the
  changelog and decision 0166.
- No live desktop trace or workspace restart was performed.
