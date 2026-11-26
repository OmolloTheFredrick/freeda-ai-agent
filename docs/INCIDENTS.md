# Freeda incidents

A running log of failures Freeda caused or hit: a conversation resuming the wrong
OpenCode session, a turn answered as the wrong person, a card that never reached
the owner, a turn left "running" after it was stopped. One section per incident.

Add a new section per incident. Keep it factual: symptoms, evidence (`file:line`,
a command and its output, or a quoted signature), the causal chain, the root
cause, and the fix or planned fix. Do not paste secrets, account emails or key
material; refer to a key by its position, never by its value.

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
