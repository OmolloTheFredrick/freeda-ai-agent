# 0021: Telegram resolves a principal per sender

- Date: 2026-11-22
- Status: accepted
- Source: implementation spec v3 §8.3, §8.6, §16 (V5); Telegram bridge

## Question
How does Freeda know *who* she is talking to on Telegram, so each person gets
their own memory, sessions and tool permissions instead of everyone running as
the owner?

## Finding
The identity machinery already existed but was not wired in:

- `freeda_core/access.py` resolves a surface plus credentials to a `Principal`,
  and already parses `[surfaces.telegram.map]` (`access.py:250-266`) and
  resolves it (`access.py:325-334`), raising `PermissionError` for an unmapped
  id exactly as the spec's §8.3 requires.
- Tool policy (`freeda_core/policy.py`) and every store already key off the
  principal: `paths.principal_root(pid)` for memory, working files, segments and
  the archive; `access.current()` in each tool; `policy.decide` per role.
- But the bridge never passed a principal: `telegram_bridge._run_turn` called
  `mobile_bridge.run_turn` without one, and `run_turn` called `client.chat`
  without one, so `_turn_principal` fell back to `OWNER_LOCAL`
  (`local_qwen_client.py:3292`). The Telegram mode was also a single global
  (`telegram_bridge.py:47-54`), so two people shared one mode.

## Decision
- `mobile_bridge.run_turn(..., principal=None)` forwards a principal to
  `client.chat` only when one is given, so the phone and other callers are
  byte-for-byte unchanged. It appends one authoritative *identity note* naming
  the person and role to the system prompt for those turns (`_principal_note`).
- `telegram_bridge.principal_for(user_id)` resolves the sender through
  `access.resolve_principal("telegram", {"user_id": ...})`, returning `None`
  when unmapped. With no `access.toml` this is owner-only compatibility mode
  (an allow-listed id is the owner).
- `_on_message` resolves the sender after the existing allow-list and chat
  checks, and stays silent for an unmapped id (matching the allow-list); a
  mapped id is passed into `_run_turn` and on to `run_turn`. `_on_callback`
  applies the same check, so approval taps are attributed to the same person.
- Telegram mode and "last chat" are per chat: `telegram_mode(chat_id)` /
  `set_telegram_mode(mode, chat_id)`, with the top-level value kept as the
  default so the existing no-argument calls still work.
- A documented sample, `config/access.example.toml`, ships with an owner plus
  one restricted `friend` principal and a Telegram map.

## Consequence
Each mapped Telegram id now gets its own memory store, working file, archive,
session(s) and role-filtered tools; the owner's Telegram folds into the owner's
records; a `friend` may chat but `policy.decide` denies `master_*`,
`contacts_*` and `relationship_*`. Without an `access.toml` nothing changes.
`test_telegram_bridge.py` verifies the owner turn carries the owner principal
and the identity note, a second id maps to the friend principal, an unmapped id
is refused, and the role gate blocks owner files.

## Follow-up: the note alone was not enough (2026-11-22)
Live testing showed the bridge's free chat model (`nemotron-3-ultra`) answering
"who am I?" with "I don't have your name" even though the identity note was in
the prompt. Capturing the real `system_prompt` proved the note *was* delivered;
it was simply buried at the end of a ~9 KB prompt, and the model answered from
its memory tools instead.

Two changes make identity exact without depending on model obedience:
- `local_qwen_client._identity_block` prepends a "Who you are talking to" block
  to the **top** of the system prompt for a resolved, non-local principal (the
  Telegram owner/friends). The local owner and the phone are unchanged. The
  block also tells the model to answer identity questions with the given name.
- `mobile_bridge._identity_reply` short-circuits a **bare** identity question
  ("who am I?", "who's texting?", "do you know who I am", "who am I talking
  to") and answers from the resolved principal, never from memory. A longer
  request that merely mentions identity still goes to the model, so the shortcut
  cannot hijack real tasks.

`tests/test_identity_prompt.py` covers the top-of-prompt block and the exact
replies; `test_telegram_bridge.py` adds an end-to-end check that the identity
question is answered and does **not** call the model.

## Follow-up: per-principal transcripts (2026-11-22)
Live testing showed a second, deeper leak: the PyClaw transcript was keyed by
**provider**, not principal (`freeda-openrouter.jsonl`), so every Telegram
sender wrote into the same file. Bryan's turns and Tasha's turns shared one
history: Tasha's "Hi Freeda" was answered as "Hi Bryan", and a stale
`Unknown tool: contacts_search` result from Bryan's earlier turn made the model
tell Tasha the contacts tools "aren't available in this session". One person's
history had become another's context — classic session poisoning.

A resolved non-owner principal now gets its own transcript:
- `local_qwen_client._principal_session_key(provider, principal)` returns
  `<provider>@<id>` for a non-owner, non-local principal, else `<provider>`.
- `_get_session` opens `freeda-<provider>@<id>.jsonl` for that principal and
  ignores the desktop's followed/resumed transcript.
- `_guarded_body` skips `sync_shared_chat`/`publish_shared_chat` for an isolated
  turn, so a friend's chat is never followed as, or published to, the desktop's
  shared transcript.
- The owner, local turns and the phone keep the shared `<provider>` file; the
  owner's Telegram folds into the owner's own transcript.

`tests/test_principal_sessions.py` covers the key, the isolated detection, the
per-principal file (two friends never collide), the owner's shared file, and
that an isolated turn skips the desktop shared chat while the owner's still runs
it.

## Follow-up: internet tools for family and partner (2026-11-22)
Bryan and Tasha each got the same 10 chat tools (`@read_only` + `contacts_*`)
but no way to reach the web. The web tools that exist in **chat mode** are the
two Exa tools already used by the owner — `exa_search` (semantic search) and
`exa_fetch` (clean page text); both route through the `mcporter` `exa` MCP
server and were verified live. `exa_agent` (deep research) and the keyless
`simple_web_search`/`web_search`/`web_fetch` are **not** in chat mode, so they
were left out rather than change the mode's shape.

A named group keeps the grant explicit and revocable:
```
[groups]
internet = ['exa_search', 'exa_fetch']

[roles.family]
allow = ['@read_only', 'contacts_*', '@internet']
[roles.partner]
allow = ['@read_only', 'contacts_*', '@internet']
```
Both roles move from 10 to **12** tools; their memory scopes and the
`master_*`/`relationship_*` deny are unchanged, so neither can read the other's
private scope or the owner's files. `tests/test_policy.py` covers the group
grant, that a role without `@internet` is gated, and that the owner files stay
denied end-to-end. `config/access.example.toml` now ships the group and the
family/partner roles.

## Follow-up: skills, meta, media and working memory too (2026-11-22)
Bryan and Tasha could chat, read contacts and reach the web, but could not
inspect their own toolset, use skills, or keep a scratchpad — all tools the owner
has in the same chat mode. Four more named groups extend the family/partner
`allow`:
```
meta    = ['list_all_tools', 'list_all_skills']
skills  = ['skill_*']
working = ['working_*', 'context_*']
media   = ['media']
```
Both roles move from 12 to **30** chat tools. The grants are safe by
construction: `list_all_tools` already filters to the caller's own policy;
working memory and pinned context are keyed per `(principal, session)`; and
`skill_add` writes a **draft** that needs the owner's approval (these roles set
`approvals = 'owner'`). Power tools and owner files stay blocked — `exec`,
`email`, `mpesa_transactions`, `memory_add`/`memory_search`/`forget`,
`identity_add`, `self_*`, `switch_mode`, `master_*` and `relationship_*` remain
denied. Roles stay `modes = ['chat']`; every granted tool lives in chat mode, so
no mode was added. `tests/test_policy.py` covers the four groups, that a role
without them is gated, and that power/owner tools stay denied.

## Follow-up: long-term memory writes, and a hard partner boundary (2026-11-22)
Bryan and Tasha could read memory (`recall`) but not save any. `@memory_write`
= `['memory_add', 'remember']` now extends the family/partner `allow` (30 → 32
tools each). One bug surfaced while wiring it: `remember` defaulted `scope` to
`owner`, and reads are filtered to the role's `memory_scopes`, so a family note
would be stored but invisible to its author. `freeda_core.mem.default_scope()`
now returns the writer's own `role:<role>` scope for a non-owner (`owner` for the
owner), and both `remember` and the legacy `memory_add` use it.

Isolation is layered, so "no tool can show Bryan Tasha's data" holds:
- The store is per principal (`principals/<pid>/memory.db`), so a family read
  never opens the partner's DB.
- Inside a store, `_scope_clause` filters reads to the role's scopes; `family`
  has `['role:friend', 'role:family']` and no `role:partner`, so a
  partner-scoped row stays invisible even in the same file.

On top of that, the `family` identity block (both `local_qwen_client.
_identity_block` and `mobile_bridge._principal_note`) now carries a hard
boundary: Tasha is Fred's partner; her private life is off limits; only her
basic contact details and the fact she is Fred's partner may be shared; never
access, search, fetch, summarise or repeat anything sensitive or intimate about
her through any tool or memory; refuse with "That's private to Tasha." This is
the requested belt-and-suspenders so a tool added later still cannot expose her.

`tests/test_mem.py` covers the default scope and that a family read filter hides
a `role:partner` row; `tests/test_policy.py` covers the `@memory_write` grant
staying narrow; `tests/test_identity_prompt.py` covers the boundary text in both
prompt sites.

## Follow-up: scope the injected block and `memory_inspect` to the reader (2026-11-22)
Two read paths still depended on the *ambient* principal rather than the person
being served:

- `retrieve.for_turn` built the `[Relevant memory]` block with whatever
  `access.effective()` was set to. Inside a guarded turn that is the reader, but
  a block built outside `access.use` (or under another principal) fell back to
  the owner and could inject owner/partner-scoped rows. `retrieve._reader()`
  now resolves the principal the block is for and `for_turn` enters
  `access.use(reader)` for the whole candidate pass, so `mem` and `archive`
  filter to that reader's scopes no matter who called it.
- `memory_inspect` by **explicit id** called `mem.inspect`, which read the item
  with no scope check; `memory_inspect` with a query was already filtered, but a
  known id bypassed it. `freeda_core.mem.visible()` now gates `inspect`, so an
  out-of-scope id returns "no memory item" instead.

`tests/test_retrieve.py` covers the block with no ambient principal and under a
guarded turn (owner/partner rows absent, the family row present);
`tests/test_mem.py` covers `memory_inspect` hiding an explicit out-of-scope id.
Full suite 311 passed (was 308).

## Follow-up: shell for family/partner, and a shared contacts directory (2026-11-22)
Bryan asked what Freeda knew about him and was refused. Three things were wrong.

First, `exec` was still denied to family/partner — the earlier follow-ups left it
out and this record said so. It is now in both roles' `allow` alongside the other
chat-mode grants. The reversal is deliberate: `master_*`/`relationship_*` stay
denied, so the shell does not open the owner's files or the partner's scoped
memory.

Second, the contacts tools refused non-owners in **code**, not just policy:
`ContactsSearchTool`/`ContactsGetTool` returned "contacts are owner-only" for any
principal without the `owner` scope, even though the role policy already granted
`contacts_*` to friend/family/partner. Contacts are a shared people directory, so
reads now resolve through `_contacts_text()`: a non-owner reads the owner's
`principals/owner/contacts.md` (the directory, including their own record) plus
their own `contacts.md` once the owner approves additions, merged and
de-duplicated by name. A family member can therefore ask about himself and his
contacts and get an answer; partner-scoped `memory.db` rows and the owner's
`master.md` remain out of reach.

Third, the `family` prompt (both `local_qwen_client._identity_block` and
`mobile_bridge._principal_note`) now says plainly that what Freeda knows about
Bryan is his to hear — answer, do not refuse — kept separate from the unchanged
Tasha boundary.

`tests/test_policy.py` covers the `exec` grant (and that owner files stay
denied); `tests/test_memory_files.py` covers a family read of the shared
directory plus their own addition; `tests/test_identity_prompt.py` covers the
positive instruction beside the boundary. Full suite 314 passed (was 311).

## Follow-up: one live turn and one turn at a time per principal (2026-11-22)
The bridge ran every surface through a single `LocalLMClient` behind one
`asyncio.Lock` (`TURN_LOCK`), and wrote one cross-process `~/.freeda/live_turn.json`
for whoever asked last. Two consequences: a Telegram family/partner turn
overwrote the owner's live-turn snapshot, so their prompt flashed into the
owner's window; and any turn waited on every other (the Telegram path even
replied "still working").

- `live_turn` is now per principal: the owner keeps `live_turn.json`, a resolved
  non-owner gets `live_turn.<id>.json`. `begin`/`event`/`finish` record the turn's
  file, and `snapshot`/`owner`/`claim` take an optional `principal` that defaults
  to the owner, so the desktop and phone never read another person's turn.
- Turns run concurrently: the owner keeps the shared client and `TURN_LOCK`; each
  non-owner principal gets its own client and lock from `_client_for` /
  `_turn_lock`. `any_turn_active()` (used by `bridge_info`, `/status` and the
  restart wait) reports any of them. The Telegram path no longer rejects a turn
  while another is running.
- `surface.claim` now rides a `ContextVar` (`surface._CURRENT`) so two turns in
  one process each keep their own face; the process-wide `_CLAIMED` stays only as
  a fallback for a caller that never entered a claim. `access.principal_key()`
  is the one key helper, reused by transcripts and live turns.
- A non-owner turn skips the cross-process shared-chat lock
  (`local_qwen_client`), since it does not touch the desktop's shared chat, and
  approval cards route to the asking person's own Telegram chat
  (`telegram_bridge._card_chat`).

`tests/test_live_turn.py` covers per-principal file isolation and the per-turn
surface; `tests/test_bridge_concurrency.py` proves two principals' turns overlap
(a barrier would deadlock a serialised pair) and keep their own client, lock and
snapshot. Full suite 324 passed (was 314).
