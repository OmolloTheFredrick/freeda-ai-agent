# Code session-swap incidents

A running log of times a Freeda conversation silently resumed the wrong OpenCode
session — usually a read-only subagent (`explore`) child session — so later turns
were answered without the project's file and shell tools.

Add a new section per incident. Keep it factual: symptoms, evidence (`file:line`,
a command and its output, or a quoted signature), the causal chain, the root
cause, and the fix. Do not paste secrets, account emails or key material; refer to
a key by its position, never by its value.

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
