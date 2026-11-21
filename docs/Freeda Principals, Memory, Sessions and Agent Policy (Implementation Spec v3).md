# Freeda: Principals, Memory, Sessions and Agent Policy (Implementation Spec v2)

This is the consolidated, re-ordered spec for a coding agent: it merges the earlier proposals, the external review and the code verification into one plan of ten independently shippable phases. Build owner-only first, but carry principal, scope and provenance fields from day one. Do not start phase N+1 until phase N's acceptance criteria pass.

## 1. Corrections folded in

The earlier drafts had verified errors. This table is authoritative; where an older draft disagrees, this wins.

| # | Earlier draft said | Verified finding | Consequence in this spec |
| --- | --- | --- | --- |
| C1 | Phase 0 removes the dev token and generates a random one printed to the terminal | The phone app hard-codes GATEWAY\_TOKEN (config.ts) and pairing does not exist yet, so this bricks the phone | Phase 0 keeps FREEDA\_MOBILE\_TOKEN from .env as source of truth; generation happens only with a delivery channel (token shown in the desktop UI plus an app config field) |
| C2 | PyClaw has SessionManager.open / in\_memory / write\_header | PyClaw has a Session class with save(path), load(path), add\_raw and a private \_truncate; no native compaction | Rotation is ours. Session.save writes one JSON object, not JSONL, so write our own journal-style serializer for segments and keep PyClaw's journal format |
| C3 | Python 3.10+ and tomllib | tomllib is 3.11+; the venv is 3.12 | State Python 3.11+ |
| C4 | Context variables never cross threads | run\_in\_executor does not propagate context; since 3.12 call\_soon\_threadsafe and run\_coroutine\_threadsafe copy the caller's context | Keep the remedy (explicit principal argument, set inside the coroutine, to\_thread or bind for executors) but do not assert the blanket claim; test the real hand-off |
| C5 | Per-principal sessions/ manifests plus sessions.json | Two indexes will drift | Extend both \~/.freeda/sessions.json and \~/.freeda/code\_sessions.json (or demote the latter to a derived view); record the choice in docs/decisions/ |
| C6 | Turn lifecycle covers PyClaw surfaces | Code-mode turns spawn OpenCode subprocesses | The principal is threaded into code\_backend and its environment, or code turns fail closed |
| C7 | Callers of identity\_add/get are email\_recipients.py and email\_signature.py | Also agent.py (tool registration and system prompt), context.py mode lists, skill\_tools.py | Migration updates prompts and mode lists too, with deprecated aliases for one release |
| C8 | Accounts, PIN and QR pairing first | Tailscale identity covers off-LAN with no PIN or QR to maintain | Tailscale is the primary route, PIN/QR the fallback; accounts and agent-tier enforcement wait for a second principal |
| C9 | Forgetting and secrets handled later | Tool output already leaked a bot token into a transcript; the FTS index would make secrets searchable | Redaction at ingest and cascade delete ship in Phase 4, before compaction |
| C10 | Four stacked summary layers | Each summary-of-summaries layer erodes detail | Retrieval over the raw archive is primary; chronicle and snapshot are computed on demand and cached |
| C11 | tests/ with pytest assumed | The repo has only standalone test\_\*.py scripts | Introducing pytest and tests/ is a deliberate new convention, recorded in docs/decisions/ |

## 2. Goals, non-goals and scope

Goals:

- G1. Every turn carries a verified Principal (who is asking, through which surface); everything else is written against it.
- G2. Memory markdown files split by purpose: master.md, contacts.md, relationships.md and identity.md, with get/set tools and per-entry scopes.
- G3. One logical chat session per principal and one per project. All other sessions are hidden from the workspace but searchable by Freeda through memory.
- G4. Recall across sessions, and inside a session after compaction, from a lossless archive with provenance.
- G5. Automatic compaction with hand-over into the next segment, never blocking the user.
- G6. A policy file setting what the main agent, sub-agents and sub-sub-agents (PyClaw and OpenCode) may do, with narrowing enforced by code.
- G7. Device identity: Tailscale first, PIN/QR pairing as fallback, Telegram id mapping.
- G8. Explainable denials and an append-only audit trail.

Non-goals: multi-tenant hosting, cloud sync, encryption at rest, replacing PyClaw or OpenCode internals, a management UI (files plus owner CLI first), voice or biometric identity.

Scope rule: there is one human user today. Build the owner-only behaviour first; every record and config carries principal, scope and provenance fields from day one, all holding a single value. Build the enforcement code paths and their tests, but no UI for people who do not exist yet.

## 3. Design principles

1. Principal first: no data access, tool call or session lookup without a current principal.
2. Isolation by construction: each principal has its own data root and database file, so a guest handle points elsewhere rather than being checked and refused. The only cross-root read is the audited shared\_view function.
3. Fail closed: missing principal, missing config entry or unparseable policy means deny. One exception: if access.toml does not exist, run in documented owner-only compatibility mode.
4. Enforce in code, never in prompts: filter data before it enters model context. Retrieval filters apply inside the FTS query, not only on the store handle.
5. Lossless archive, lossy working set: raw transcripts are immutable; summaries are navigation aids pointing back to raw turns.
6. Retrieval first, materialise little: summaries and a facts table are stored; chronicles and snapshots are computed on demand with a cache TTL so a large corpus is never re-summarised each turn.
7. Provenance on everything derived: summaries, facts and inbox items store source turn ranges so deletion and redaction cascade.
8. Never block a user turn on maintenance: summarising, indexing and fact extraction run at turn boundaries or in the background with fallbacks.
9. No self-escalation: tools that change access or agent policy exist only as owner CLI commands, available to no agent tier.
10. Stable prompt prefix: the system prompt does not change between compactions, keeping the local model's KV cache warm. Retrieved memories go at the end of the turn input.
11. Tool output is untrusted: a turn that consumed web, email, file or feed content is tainted and cannot write durable memory directly.
12. Explain every denial: a denied call names the gate and the reason.

## 4. Verified current state (V-items)

Record each finding in docs/decisions/\<id>.md (question, finding, consequence) before building on it. If code contradicts this spec, stop and flag it.

| ID | Status | Finding | Consequence |
| --- | --- | --- | --- |
| V1 | Amended | Session in pyclaw/pyclaw/agent/session.py: save(path) writes one JSON object {session\_id, messages:\[{role, content, timestamp, raw\_parts}\]}, not JSONL; load(path); \_truncate trims to \_max\_messages (default 100); no native compaction anywhere in pyclaw/ | Own rotation with our own journal-style serializer; do not reuse Session.save for segments |
| V2 | Confirmed | aimemory is FTS5 keyword search with search\_memories, update\_memory and delete\_memory by id; no vector or graph | Keep for curated facts; forgetting has a real delete path |
| V3 | Confirmed, contradicts the earlier assumption | PyClaw transcripts are a version-3 event journal: first line {type: session, version: 3, id}, then {type: message, id, message: {role, content}, parentId?}. 30 .jsonl.\<ts>.bak backups sit beside 2 live files. Code-mode transcripts are flat {ts, backend, role, content} | Journal-aware ingestion: read record.message.role and content, skip non-message records, skip .bak files |
| V4 | Confirmed | mobile\_bridge.py defaults TOKEN to the dev token, handle\_client compares token != TOKEN (not constant-time), binds 0.0.0.0; config.ts hard-codes the LAN URL and the same token | See C1; Phase 0 is implemented |
| V5 | Confirmed, amended | telegram\_bridge.py ALLOWED\_USERS (from TELEGRAM\_ALLOWED\_USER\_ID) gates both the message and the callback-query paths; optional TELEGRAM\_ALLOWED\_CHAT\_ID; turns reach the agent through the shared mobile\_bridge.run\_turn, not assistant.ask | Resolve and set the principal in run\_turn, covering both entry points |
| V6 | Confirmed | agent.discover\_tools scans for BaseTool subclasses; select\_tools(found, modules, mode); context.combined\_tools(modes) returns None for all, an empty list for none, else a list; tools are built once at startup | Policy gate filters the list; per-turn data comes from the ContextVar |
| V7 | Confirmed | LocalLMClient uses \_LoopThread with run\_coroutine\_threadsafe; freeda\_memory.py and mobile\_bridge.py do the same | See C4 |
| V8 | Confirmed | approvals.py: ApprovalBroker, request\_approval(..., options=\[{id, label, description}\], timeout), BROKER singleton; skill\_tools has STATUS\_DRAFT and activate | Reused for identity edits, pairing and the inbox |
| V9 | Confirmed | freeda\_sessions.set\_context stores context on the index entry; context\_utils exposes context\_info and context\_percent | Compaction trigger |
| V10 | Confirmed | code\_backend.handoff consumes the OpenCode compaction role; sub-agent sessions surface in the workspace | Import, never re-compact |
| V11 | Confirmed | A project is a code folder (code\_backend.workdir()); \~/.freeda/code\_sessions.json keys c-\<ts>-\<hex> hold {folder, backends} | One logical session per code folder |
| V12 | Confirmed, broader | Callers also include agent.py (import and system prompt), context.py mode lists and skill\_tools.py; email\_signature.py uses a hard-coded path constant | Migration updates all of them (C7) |

Context window (resolved): DEFAULT\_CONTEXT of 8,192 is only the unknown-model fallback. The configured local model qwen/qwen3.5-9b is 32,768 in CONTEXT\_WINDOWS, so 15% is about 4,915 tokens and the existing 6,000-character hand-off cap (about 1,500 tokens) already fits. Always compute the cap from the real window per model; the cloud route (deepseek-v4.1-flash:free) needs its own entry.

## 5. Target architecture

### 5.1 Module layout

New logic lives in a package so the flat tree does not grow. Existing modules get thin integration edits only; PyClaw tool adapters stay at the repo root, following how jira\_tools.py is registered in agent.py.

```
freeda_core/
  paths.py         FREEDA_HOME, per-principal roots, 0700 dirs / 0600 files, atomic write
  access.py        Principal, ContextVar, config loading, role resolver
  policy.py        decide() and explain(): mode, role, principal, agent, taint gates
  taint.py         per-turn untrusted-content tracking
  redact.py        secret patterns applied before anything is stored
  memory_files.py  markdown entry parser/writer, scopes, shared_view
  sessions.py      logical sessions on top of freeda_sessions.py
  archive.py       per-principal SQLite: turns, FTS5, summaries, facts, inbox
  recall.py        search, drill-down, on-demand snapshots
  facts.py         curated facts, supersession, memory inbox
  compaction.py    trigger, procedure, hand-over builder, rotation
  agents.py        agent policy schema, narrowing, spawn
  accounts.py      Tailscale mapping, devices, pairing tickets, token verification
  audit.py         append-only JSONL audit log
memory_file_tools.py   master_*, identity_*, contacts_*, relationship_* adapters
recall_tools.py        session_recall, session_search, memory_snapshot, compact_now
agent_spawn_tools.py   spawn_agent adapter
tests/
```

Dependency rules: freeda\_core imports nothing from UI or surface modules; each SQLite connection is per thread, WAL mode, with a busy timeout; no module reads another principal's root except through memory\_files.shared\_view.

### 5.2 On-disk layout

Markdown memory lives under \~/.freeda/, not \~/.pyclaw/, because macOS APFS is case-insensitive and identity.md would collide with PyClaw's IDENTITY.md.

```
$FREEDA_HOME                 default ~/.freeda, mode 0700
  config/
    access.toml              roles, principals, surface mappings
    agents.toml              agent-tier policy
  global/
    identity.md              Freeda's own self; there is one Freeda
    identity.pending.jsonl   proposed edits awaiting owner approval
  principals/<pid>/          one root per principal; the owner's pid is 'owner'
    master.md                owner-only private notes (others: profile.md, same format)
    contacts.md  relationships.md  working.md
    archive.db               turns, FTS5, summaries, facts, inbox
  state/
    accounts.db              devices and pairing tickets (hashes only)
    audit.jsonl
    bridge_token             0600
  backups/<timestamp>/       migration backups
  sessions.json              existing index, extended (single source of truth)
  conversations/*.jsonl      existing code-mode transcripts
```

PyClaw's \~/.pyclaw/sessions/\*.jsonl stays where it is. New segment files are created beside it as \<logical-id>.seg\<N>.jsonl. Existing transcripts are never edited in place.

### 5.3 Turn lifecycle

1. A surface receives a prompt and produces credentials (local, token, tailnet identity, Telegram id).
2. access.resolve\_principal(surface, credentials) returns a Principal or rejects the request.
3. The turn coroutine sets the current principal inside itself.
4. sessions.resolve(principal, kind, project) returns the logical session and its active segment file.
5. Effective tools = mode gate, then role rules, then principal overrides, then agent-tier grant, then taint rules.
6. Context assembly: stable system prompt, then the hand-over block if the segment is new, then segment history. Retrieved memory is appended to the user input.
7. The agent runs; memory tools receive a scoped handle for the current principal; untrusted results taint the turn.
8. After the turn: redact, ingest into the principal's archive, record usage, schedule compaction if the threshold was crossed, write an audit record.

### 5.4 Environment variables

| Variable | Default | Meaning |
| --- | --- | --- |
| FREEDA\_HOME | \~/.freeda | Root for new state; tests point it at a temp directory |
| FREEDA\_POLICY\_DEBUG | off | Log every policy decision with its gate |
| FREEDA\_COMPACT\_THRESHOLD | 0.70 | Context fraction that triggers compaction |
| FREEDA\_COMPACT\_TARGET | 0.30 | Context fraction after compaction |
| FREEDA\_COMPACT\_MODEL | main model | Model or route for summaries |
| FREEDA\_ARCHIVE | on | 0 disables ingestion (emergency switch) |
| FREEDA\_BRIDGE\_HOST, FREEDA\_BRIDGE\_PORT | 0.0.0.0, 18789 | Bridge bind address and port |
| FREEDA\_MOBILE\_TOKEN | from .env | Still honoured as source of truth until pairing exists |

## 6. Phase order

The earlier drafts listed phases out of order. This is the dependency order; each phase must leave owner behaviour unchanged unless stated.

| Phase | Name | Depends on | Status |
| --- | --- | --- | --- |
| 0 | Hardening and test scaffold | none | Implemented |
| 1 | Principal and access resolver | 0 | Ships now |
| 2 | Markdown memory split | 1 | Ships now |
| 3 | Session model and visibility | 1 | Ships now |
| 4 | Archive, recall, redaction, forgetting | 1, 3 | Ships now |
| 5 | Compaction and hand-over | 4 | Ships now |
| 6 | Facts and memory inbox | 4, 5 | Next |
| 7 | Chronicle and snapshot on demand | 4, 6 | Later |
| 8 | Agent policy and spawn | 1 | Later; matters once a second tier exists |
| 9 | Identity for non-owners | 1, 8 | Deferred until a second principal or an unjoinable device |

If other people will use Freeda soon, move phase 9 up, but phases 0 and 1 stay first.

## 7. Phase 0: hardening and test scaffold

Status: implemented. The tasks and acceptance below stay as the reference for what was built. Original goal: remove the worst existing risk and make everything after it testable, with no new features.

Tasks:

1. freeda\_core/paths.py: home() reads FREEDA\_HOME; principal\_root(pid); ensure\_private\_dir(path) at mode 0700; write\_private(path, data) writes atomically (temp file in the same directory, os.replace, mode 0600). Later modules obtain paths only from here.
2. Bridge token (corrected, see C1): resolve in this order: FREEDA\_MOBILE\_TOKEN (.env stays the source of truth), then state/bridge\_token. Remove the literal dev token from mobile\_bridge.py. If neither exists, refuse to start the bridge with a clear message and a one-line command that creates a token file and prints it; do not silently generate one, because the phone app cannot receive it yet. Compare with hmac.compare\_digest. Rate-limit failed handshakes per remote address: 5 failures in 60 seconds blocks that address for 5 minutes. Keep the bind address configurable and default it to the LAN interface only when the owner opts in.
3. Phone app: remove the hard-coded GATEWAY\_TOKEN in config.ts in favour of a settings entry the owner fills in once; document it in the app README.
4. Test scaffold: pytest.ini (testpaths = tests), requirements-dev.txt with pytest (do not touch the pinned requirements.txt), tests/conftest.py with a freeda\_home fixture that sets FREEDA\_HOME to tmp\_path and clears cached paths.
5. docs/decisions/ with a template, plus the first decision record for the pytest convention (C11).

Acceptance:

- Without a token the bridge refuses to start with instructions; with FREEDA\_MOBILE\_TOKEN the phone still connects; a wrong token is rejected; the sixth bad attempt inside a minute is refused without comparing the token.
- test\_paths.py (permissions, atomic write) and test\_bridge\_token.py (resolution order, constant-time compare, rate limit) pass.
- No behaviour change on the desktop.

## 8. Phase 1: principal and access resolver

Goal: introduce the principal concept and one policy decision function, with no behaviour change for the owner.

### 8.1 Data model

```python
@dataclass(frozen=True)
class Principal:
    id: str                      # 'owner', 'tg-123456', ...
    name: str
    kind: Literal['human', 'bot', 'service', 'agent']
    role: str                    # key into roles
    surface: str                 # desktop, terminal, workspace, orb, mini, phone, tv, telegram, cron
    device_id: str | None        # set for paired or tailnet devices
    auth: Literal['local', 'token', 'tailnet', 'telegram', 'none']
    parent: str | None = None    # for agent principals: the spawning principal's id
```

OWNER\_LOCAL (role owner, surface desktop, auth local) is used by the desktop, terminal and CLI paths, which are trusted because they run inside the owner's login session. surface.py already tracks the face a turn arrived on, so surface.claim(...) carries the principal.

### 8.2 Configuration: config/access.toml

```toml
version = 1

[groups]
memory = ['master_*', 'identity_get', 'contacts_*', 'relationship_*', 'memory_*', 'session_*', 'recall_*']
read_only = ['*_get', '*_search', 'list_*', 'recall_*']

[roles.owner]
modes = ['chat', 'plan', 'work', 'code']
allow = ['*']
deny = []
memory_scopes = ['owner', 'all']
approvals = 'self'

[roles.friend]
modes = ['chat']
allow = ['@read_only']
deny = ['master_*', 'contacts_*', 'relationship_*']
memory_scopes = ['all', 'role:friend']
approvals = 'owner'

[roles.guest]
modes = ['chat']
allow = ['identity_get']
deny = ['@memory']
memory_scopes = ['all']
approvals = 'none'

[[principals]]
id = 'owner'
name = 'Owner'
role = 'owner'
kind = 'human'
surfaces = ['desktop', 'terminal', 'workspace', 'orb', 'mini', 'phone', 'tv']

[surfaces.telegram.map]
'123456789' = 'owner'
```

Rules: tool names match with fnmatch; @name expands a group; deny always wins; unknown role, principal or surface is denied. Validate at load (unknown keys, bad globs, missing role, duplicate ids) and refuse to start with a clear message rather than guess. Only access and agent policy use TOML; the memory files stay markdown with no JSON mirror, because two copies drift.

### 8.3 Resolution

access.resolve\_principal(surface, credentials) returns a Principal. Local surfaces (desktop, terminal, workspace, orb, mini) resolve to the owner without credentials. Phone and TV resolve from a verified device identity (phase 9; until then the shared token maps to the owner with auth='token'). Telegram resolves through surfaces.telegram.map, and an unmapped id is rejected exactly as today's allow-list rejects it. Everything else is denied.

### 8.4 Carrying the principal across threads

```python
_current: ContextVar[Principal | None] = ContextVar('freeda_principal', default=None)

def current() -> Principal: ...      # raises NoPrincipal when unset (fail closed)
@contextmanager
def use(p: Principal): ...           # sets and resets the variable
def bind(fn): ...                    # captures the current context for executors
```

The client runs the agent on a separate event-loop thread. Pass the principal as an explicit argument to LocalLMClient.chat and achat, and wrap the turn coroutine body in `with access.use(principal):`, so the variable is set inside the coroutine rather than before it. Wrap blocking tool work handed to run\_in\_executor with access.bind(...), or use asyncio.to\_thread, which copies the context. A test must run a fake turn through the real thread hand-off and assert current() inside a tool. Fail-closed requires OWNER\_LOCAL to be the explicit principal on every existing local path, or every current call breaks.

### 8.5 Policy decision

```python
@dataclass(frozen=True)
class Decision:
    allowed: bool
    gate: Literal['mode', 'role', 'principal', 'agent', 'taint', 'none']
    reason: str

def decide(tool: str, *, mode: str, principal: Principal, agent: AgentGrant | None = None) -> Decision: ...
```

Gates run in order and the first denial wins: (1) mode allowlist from context.combined\_tools; (2) role modes, allow and deny; (3) principal-level overrides; (4) agent-tier grant (phase 8); (5) taint rules. Compatibility mode: if access.toml does not exist, gates 2 and 3 allow everything for the owner and deny everything for any other principal, and a one-time notice is logged. policy.explain returns the same decision for display; FREEDA\_POLICY\_DEBUG=1 logs every decision.

### 8.6 Integration points

- surface.claim(...) carries the principal; surface.turn\_note() names the principal and role. The principal rides the existing source argument: assistant.ask already calls live\_turn.begin and then surface.claim.
- assistant.ask(text, source) resolves the principal and passes it to the client.
- LocalLMClient.chat/achat takes the principal, sets the context variable inside the coroutine, and filters the tool list through policy.decide before the agent sees it.
- mobile\_bridge.py resolves at handshake, keeps the principal on the socket and passes it into the turn. The Telegram bridge resolves and sets the principal in the shared mobile\_bridge.run\_turn core, which covers both the message and the callback-query entry points.
- agent.py REPL, CLI and desktop paths pass OWNER\_LOCAL.
- code\_backend and its OpenCode subprocess environment receive the principal id (C6).
- live\_turn.begin(...) records the principal id and surface.
- meta\_tools.list\_all\_tools names the denying gate and reason per tool via policy.explain.

### 8.7 Acceptance

With no access.toml the desktop behaves exactly as before. With a sample config, a simulated guest turn sees only its allowed tools and list\_all\_tools explains each blocked tool. Any store call without a principal raises NoPrincipal. tests/test\_access.py covers config validation, per-surface resolution, Telegram map hit and miss, decide for allow, deny, deny-beats-allow, group expansion, compatibility mode, fail-closed, and the thread hand-off test.

## 9. Phase 2: markdown memory split

Goal: separate the polluted freeda\_identity.md into four purpose-built files with tools, scopes and a safe migration.

### 9.1 Files and ownership

| File | Holds | Tools | Writes |
| --- | --- | --- | --- |
| master.md | Private owner notes between owner and Freeda: facts, secrets, private preferences (other principals get profile.md in the same format) | master\_get, master\_set | Owner only; tainted turns cannot write |
| contacts.md | The directory of people: name, channels, org, tags | contacts\_get, contacts\_search, contacts\_set | Owner; through approval when tainted |
| relationships.md | Edges, not prose: person to owner or Freeda, kind, tone and register hints | relationship\_get, relationship\_set | Draft then approve |
| identity.md (global) | Freeda's own self: facts, personality, characteristics, principles, tendencies, preferences | identity\_get, identity\_set | Draft then approve, owner only commits |

Contacts, people and logins are three different things: contacts.md is the directory, relationships.md holds edges, and a principal (login) is separate and links to a contact by id. This removes the duplicated-record mess in today's identity file.

### 9.2 Entry format

Markdown stays the source of truth, human-editable and parseable, with a small structured block per entry:

```
## Entry title
<!-- id: e_8f3a1c  scope: owner  updated: 2026-11-21  source: turn:owner-chat.seg2#41-44 -->
Body text.
```

Scopes: owner (never leaves the owner root), all (shareable), role:\<name>. Scope is per entry, and for contacts per field where needed, because a phone number may be shareable while notes about the person are not. memory\_files.py is the only module that parses and writes these files; loaders return only entries the current principal's memory\_scopes allow, before anything reaches the model.

### 9.3 Injection-resistant writes

identity.md and relationships.md are a prompt-injection target: a web page, email or guest message could try to rewrite Freeda's principles. Writes are proposed to identity.pending.jsonl (or the relationship draft queue) and committed only after the owner approves through the approvals broker, reusing the skill\_tools draft-then-approve flow. A tainted turn (see section 15) can propose but never commit.

### 9.4 Tool naming and aliases

identity\_\* now means Freeda's own self. identity\_add and identity\_get previously operated on the owner's profile, so keep them as deprecated aliases writing to master.md for one release and log each use. Update every caller found in V12: email\_recipients.py, email\_signature.py, agent.py (registration and system prompt), context.py (mode lists), skill\_tools.py, and any saved prompts.

### 9.5 Migration

1. Back up all existing files to backups/\<timestamp>/ first; migration is idempotent and re-runnable.
2. Map today's freeda\_identity.md: owner profile lines go to master.md; relationship paragraphs (for example the family and colleague notes) become edges in relationships.md; contact fallbacks go to contacts.md; Freeda's self notes seed identity.md.
3. Fix mis-parsed lines, including the duplicated "User is ..." lines that carry one person's contact details on two people.
4. freeda\_contacts.md becomes contacts.md; freeda\_working.md becomes principals/owner/working.md.
5. Leave a read-only stub at the old paths pointing at the new location for one release.

### 9.6 Acceptance

A dry-run migration prints a diff and changes nothing; a real run is reversible from backups. email\_recipients and email\_signature produce identical output before and after. A guest principal in tests gets zero entries from master.md. An injected "update your principles" instruction in fetched web content results in a pending proposal, never a written line.

## 10. Phase 3: session model and visibility

Goal: one logical chat session per principal, one per project, everything else hidden from the workspace but still known to Freeda through memory.

### 10.1 Session index fields

Extend both existing indexes with the fields below: \~/.freeda/sessions.json (chat sessions, the master) and \~/.freeda/code\_sessions.json (project sessions, keys c-\<ts>-\<hex>, value {folder, backends}); alternatively demote code\_sessions.json to a derived view and record the choice in docs/decisions/. copilot\_sessions.json is a third, narrower index. set\_title already accepts extra keyword fields, so no migration is needed. Existing keys are opaque 12-hex ids, so one chat per principal is a principal-to-session-id mapping held in a small sidecar or reserved entry, never a rename of keys.

| Field | Values | Meaning |
| --- | --- | --- |
| kind | chat, project, internal | Logical category |
| visibility | workspace, hidden | Whether the workspace sidebar lists it |
| principal | id | Owner of the session |
| parent | logical id or null | Spawning session (sub-agent runs) |
| project | folder path or null | Code folder for project sessions |
| segments | list of file names | Physical transcripts, oldest first |
| active\_segment | file name | The segment turns append to; swapped atomically |
| summary, compactions | text, list | Latest summary pointer and compaction records |

### 10.2 Rules

- One chat session per principal, shared across that principal's surfaces. One global session would let anyone you add read your transcript. Telegram messages from the owner fold into the owner's chat session.
- One project session per code folder (V11), stitched across rotated segments by compaction records, so the sidebar shows one Chat row and one row per project.
- Hidden by default: sub-agent runs, cron and automation, terminal one-offs, widget one-shots such as news summaries and titles, and compaction workers. Hidden sessions are still ingested into the archive.
- Filter at the chokepoint: list\_sessions and list\_project\_sessions in mobile\_bridge.py and workspace.py; the widget renders what it is handed.
- Visibility is a display concern, not a knowledge one: Freeda still recalls hidden sessions through the archive.

### 10.3 Acceptance

Existing sessions are back-filled with kind, visibility and principal=owner on first load without rewriting transcripts. The workspace lists exactly one Chat and one entry per project; a sub-agent run does not appear but its summary is searchable after phase 4. A second principal in tests never sees the owner's session in any list call.

## 11. Phase 4: archive, recall, redaction and forgetting

Goal: a lossless, searchable archive with provenance, so recall works before any compaction exists as a safety net. Retrieval is primary (C10).

### 11.1 Archive schema (per principal, archive.db)

```sql
CREATE TABLE turns (
  id INTEGER PRIMARY KEY, session TEXT, segment TEXT, seq INTEGER,
  role TEXT, source TEXT,            -- source: user, assistant, tool:<name>, summary
  ts INTEGER, scope TEXT DEFAULT 'owner', tainted INTEGER DEFAULT 0,
  content TEXT, redacted INTEGER DEFAULT 0, deleted_at INTEGER);
CREATE VIRTUAL TABLE turns_fts USING fts5(content, content='turns', content_rowid='id');
CREATE TABLE summaries (
  id INTEGER PRIMARY KEY, session TEXT, segment TEXT,
  turn_from INTEGER, turn_to INTEGER, body TEXT, structured_json TEXT,
  created INTEGER, stale INTEGER DEFAULT 0);
CREATE TABLE sources (derived_kind TEXT, derived_id INTEGER, turn_id INTEGER);  -- provenance
```

The principal and project columns live on the session record; because each principal has its own archive.db, a guest query cannot reach owner rows. Within one root, scope and tainted are applied inside the FTS query, not after it.

### 11.2 Ingestion

- A single archive writer is the only path into archive.db. After each turn: redact, then insert turns, then update the FTS index.
- PyClaw transcripts in `~/.pyclaw/sessions/` are a version-3 event journal: read `record["message"]["role"]` and `["content"]`, skip records whose type is not message, tolerate parentId, and skip the `*.jsonl.<ts>.bak` backups in both ingestion and the redaction scan. Code-mode transcripts in `~/.freeda/conversations/` are flat `{ts, backend, role, content}`. Existing transcripts are never edited.
- OpenCode compaction summaries are imported as segment summaries (source summary), never re-compacted. Ingestion is idempotent on (session, segment, seq) and background-safe; FREEDA\_ARCHIVE=0 disables it. Sub-agent runs ingest with parent set and visibility hidden.

### 11.3 Redaction (redact.py)

Tool outputs contain tokens and keys, and the FTS index would make them searchable. Strip them before storage: key-prefixed tokens (for example common API-key and bot-token shapes), Authorization headers, long high-entropy strings next to words like token, secret, password or key, .env-style KEY=VALUE lines, and private-key blocks. Replace with a typed placeholder such as \[REDACTED:api\_key\]. Patterns live in one file with tests, include a deliberate false-positive allowlist, and a one-time scan command runs the same patterns over existing transcripts and the aimemory database, reporting hits without printing the secrets.

### 11.4 Forgetting (cascade delete)

When the owner says "forget X":

1. Locate matching turns, summaries, facts and aimemory entries (aimemory supports delete\_memory by id).
2. Mark the source turns deleted and blank their content; keep the row so sequence numbers and provenance stay valid.
3. Via the sources table, mark every derived summary and fact stale; regenerate it from the remaining turns or drop it if nothing remains.
4. Rebuild the FTS rows and any cached snapshot or chronicle that referenced them.
5. Write an audit record that says what was forgotten by id and count, never by content.

The raw JSONL transcripts are the one place a forget cannot cleanly reach, so a forget command also offers to rewrite the affected segment (copy, drop the turns, atomic swap). This is owner CLI only.

### 11.5 Recall tools

| Tool | Behaviour |
| --- | --- |
| session\_search(query, scope?, k) | FTS5 over turns and summaries, filtered by the current principal; returns snippets with segment and turn pointers |
| session\_recall(query, k) | Searches summaries first, then drills into the raw segment for the matching range; this is how recall survives several compactions without summary-of-summary erosion |
| session\_read(id, range) | Reads a turn range from the raw archive |
| session\_list | Lists sessions the principal may see, including hidden ones, for Freeda only |

Retrieved memories are appended to the end of the turn input, never the system prompt (principle 10). Embeddings can be added later behind the same interface.

### 11.6 Acceptance

A planted fake API key in a tool result is absent from archive.db and from FTS results. Forgetting a fact removes it from turns, summaries and aimemory and marks dependants stale. A guest-scoped query returns zero rows from owner-scoped turns. A recall query in a 200-turn archive returns the right segment pointer.

## 12. Phase 5: compaction and hand-over

Goal: keep each segment within a reasonable window, automatically, in rare big steps so the local model's KV cache stays warm.

### 12.1 Trigger

context\_utils.context\_percent already measures usage per turn (V9). Compact when usage crosses FREEDA\_COMPACT\_THRESHOLD (default 70%) or a turn-count cap is hit, at a turn boundary and never mid tool-loop. The target after compaction is about 30%. Compaction is discrete, so the prompt prefix is stable between compactions.

### 12.2 Procedure (cheapest first)

1. Trim old tool outputs; they are usually the bulk of the context. If that reaches the target, stop.
2. Summarise older turns into a structured block: goal, decisions, constraints, open items, files touched; keep the recent tail verbatim.
3. Pinned items (decisions and constraints) are copied through verbatim and can never be summarised away.
4. Write the new segment file first, then swap active\_segment in sessions.json atomically (temp file plus os.replace). The old segment stays immutable.
5. Insert a compaction record in the index and a segment summary row in archive.db with turn\_from and turn\_to pointers.

### 12.3 Hand-over block

Prepended to the first turn of the new segment: newest segment summary, pinned items, recall pointers (section 20) and a short snapshot of the project or chat state. Cap it at about 15% of the real context window, computed per model from CONTEXT\_WINDOWS (about 4,915 tokens for the 32,768-token local model, so the existing 6,000-character hand-off cap in code\_backend needs no shrink). Reuse the existing hand-off caps and the code\_backend hand-off framing. Segment files use our own journal-style serializer, not Session.save (C2).

### 12.4 Summariser and failure handling

- Model is configurable via FREEDA\_COMPACT\_MODEL. A 9B local model struggles with long transcripts, so chunk and merge, or route to the cloud provider.
- Never block a user turn on the summariser. On failure or timeout, fall back to trimming tool outputs, write the new segment anyway with the raw tail, and retry the summary in the background.
- Do not double-compact: in code mode OpenCode compacts itself, so capture its compaction summary as the segment summary instead.

### 12.5 Acceptance and eval harness

The only reliable test is an eval harness: plant N distinctive facts across a long scripted conversation, compact repeatedly (at least three rotations), then assert each fact is recalled through session\_recall and appears in a hand-over block when relevant. Add a test that a summariser failure does not delay a turn, a test that the pointer swap survives a crash between the file write and the swap, and a test that pinned constraints survive three compactions verbatim.

## 13. Phase 6: facts and memory inbox

Goal: handle "this was true, now it isn't" and keep noise and injection out of master.md.

### 13.1 Facts table

```sql
CREATE TABLE facts (
  id INTEGER PRIMARY KEY, subject TEXT, predicate TEXT, object TEXT,
  scope TEXT DEFAULT 'owner', confidence REAL, status TEXT,  -- proposed, active, superseded, rejected
  superseded_by INTEGER, created INTEGER, updated INTEGER);
-- provenance lives in the sources table (derived_kind='fact')
```

Facts are extracted at compaction time with provenance (which turns) and confidence. A new fact that contradicts an active one marks the old row superseded and links superseded\_by, so "what do you know about X" is a query rather than a summary read, and history is preserved. aimemory stays for curated entities and free-form long-term notes; the facts table is the structured, provenance-carrying layer.

### 13.2 Memory inbox

Freeda proposes facts with status proposed. The owner approves in batches through the approvals broker, reusing the skill-draft pattern (STATUS\_DRAFT in skill\_tools.py). Only approved facts are promoted into master.md or contacts.md. Facts derived from tainted turns can be proposed but are flagged and never auto-promoted.

### 13.3 Acceptance

Contradicting a fact supersedes the old one and a query returns only the active version with the history reachable. Forgetting a source turn marks dependent facts stale. A proposed fact never appears in any prompt until approved.

## 14. Phase 7: chronicle and snapshot on demand

Goal: "all sessions and projects at a glance" without stacked materialised layers.

- memory\_snapshot(scope) computes a cross-session overview from segment summaries, active facts and recent turn pointers, cached with a TTL (default 1 hour) and invalidated when a source summary goes stale.
- Project chronicle: generated on demand from a project's segment summaries and facts, cached the same way, with a hard budget so a large corpus is never re-summarised on every turn.
- Both are filtered by the principal's memory\_scopes before generation, so the snapshot cannot leak owner-only material into another principal's turn.

Acceptance: a snapshot for a principal contains no owner-scoped content; a cache hit costs no model call; a forget invalidates the affected snapshot.

## 15. Phase 8: agent policy and spawn

Goal: one file declares what the main agent, sub-agents and sub-sub-agents may do, for both engines, with narrowing computed by code.

### 15.1 config/agents.toml

```toml
version = 1
max_depth = 3                 # arbitrary depth up to this maximum, not fixed tiers

[tiers.main]
tools = ['*']
memory_scopes = ['owner', 'all']
approvals = 'owner'
spawn = { max_children = 4, max_concurrent = 2 }
limits = { tokens = 200000, seconds = 1800 }

[tiers.sub]
tools = ['@read_only', 'file_read', 'web_*']
deny = ['master_*', 'identity_set', 'agents_*']
memory_scopes = ['all']
approvals = 'bubble'          # requests go up to the parent, then to the owner
spawn = { max_children = 2, max_concurrent = 1 }
limits = { tokens = 60000, seconds = 600 }

[tiers.sub_sub]
tools = ['@read_only']
memory_scopes = ['all']
approvals = 'bubble'
spawn = { max_children = 0 }
limits = { tokens = 20000, seconds = 300 }
```

Syntax mirrors OpenCode's rules (deny wins, path globs, network allowlists) so the file compiles cleanly to it.

### 15.2 Narrowing rules

- Computed, not trusted: at spawn the child's grant is the intersection of its tier config and the parent's effective grant, so a child can never exceed its parent. Depth beyond max\_depth is refused.
- No self-escalation: tools that edit permissions or this file (agents\_schema\_set) are available to no agent tier; they exist only as owner CLI commands. The principal of an agent is kind agent with parent set.
- Approvals bubble up: a sub-agent cannot approve anything; requests go to the parent, then to the owner through the approvals broker.
- Results: a sub-agent run is hidden, and its summary is ingested into the parent's archive with provenance.

### 15.3 Spawning and enforcement

- PyClaw: atlas shows subagent\_tools opted-in but no module exists, so add agent\_spawn\_tools.py: a spawn tool that calls run\_agent with the narrowed tool list, a fresh in-memory session and a parent link, running under a derived agent Principal set inside its coroutine.
- OpenCode: compile the same policy into the opencode.json permission block and map its task (sub-agent) tool through opencode\_permissions.py so one file governs both engines. Because code-mode runs are subprocesses, pass the principal and tier through the environment (C6).
- Policy debugging: list\_all\_tools names the blocking gate (mode, role, principal, agent, taint) and policy.explain prints the chain; every denial is written to audit.jsonl.

Acceptance: a sub-sub-agent cannot call a tool its parent lacks, even if its own tier allows it; an agent cannot call agents\_schema\_set at any tier; spawning past max\_depth is refused with the gate named; an OpenCode run receives a compiled permission block that matches the policy for its tier.

## 16. Phase 9: identity for non-owners

Goal: produce a verified principal for surfaces that cannot report a user id, once a second person or an unjoinable device exists. Until then, phones and TVs keep resolving to the owner through the shared token.

### 16.1 What each surface can see today

| Surface | Identity available | Route |
| --- | --- | --- |
| Telegram | from.id, chat.id, username on every message | Map ids to principals in access.toml; no new auth |
| Phone and TV | Only source IP and a shared token | Tailscale identity first; paired device token as fallback |
| Desktop, terminal, workspace | Local, trusted | OWNER\_LOCAL |
| Any surface | source and owner labels in live\_turn are self-reported | Replace with the verified principal |

### 16.2 Tailscale first

If the phone and TV can join the tailnet, tailscale whois on the connecting address yields user and device, works off-LAN, and reduces accounts to a mapping from tailnet identities to principals in access.toml. Caveats to verify: Tailscale is not installed on this machine yet, the phone app's gateway URL is hard-coded to the LAN, and it does not cover Telegram. The bridge then binds to the tailnet interface rather than 0.0.0.0.

### 16.3 PIN and QR fallback

One protocol for both: the host mints a short-lived single-use ticket. A PIN is that ticket typed (6 digits, about 2 minutes, a few attempts, then lockout); a QR is the same ticket plus host address and certificate fingerprint, as freeda://pair?host=...&ticket=...&fp=.... The device exchanges the ticket and its own public key for a per-device random token.

- Owner approval through the approvals broker: "Pair 'Fred's iPhone' as \<principal>?"
- Store only SHA-256 hashes of device tokens in state/accounts.db (tokens are high-entropy, so no password hash is needed), with per-device revoke and last-seen.
- TLS (wss) or Tailscale is mandatory before anything leaves the LAN.
- The connect handshake already carries a role field the bridge ignores; send a stable device\_id and token there, authenticate in handle\_client, store the principal on the socket and thread it into live\_turn.begin and assistant.ask.
- Retire the shared token after the first successful pairing.

### 16.4 Per-principal data roots and enforcement

Once a second principal exists, activate principals/\<pid>/ roots with their own archive.db and bind memory tools to a scoped handle at turn start, so a guest turn physically cannot open owner files. Each principal gets profile.md in place of master.md, and retrieval, snapshots and the FTS query all filter by memory\_scopes inside the query.

Acceptance: an unpaired device is rejected; a revoked device is rejected on its next message; a PIN works once, expires, and locks out after the attempt limit; a paired friend device gets chat-only access and no owner memory in any tool, search or snapshot.

## 17. Cross-cutting rules

### 17.1 Taint

taint.py marks a turn tainted once any tool result from the web, email, files, feeds or another untrusted source enters context. A tainted turn can read within its grant but cannot commit writes to master.md, identity.md, relationships.md or the facts table; it can only create proposals. Taint is recorded on the archived turn so later retrieval can flag it.

### 17.2 Audit

audit.jsonl is append-only and records timestamp, principal id, surface, tool, gate, decision and a hash of arguments, never raw content or secrets. Policy denials, forgets, pairing events, approvals and permission-file edits are always logged.

### 17.3 Privacy coupling

Every memory record gets owner and scope at write time, and retrieval filters on them. Freeda sees everything when serving the owner, and only shared or the requesting person's own data otherwise. The super-memory snapshot and the hand-over block are both built after the scope filter, not before.

### 17.4 Code conventions

Python 3.11 or newer, type hints, and `from __future__ import annotations`. Prefer the standard library (sqlite3 with FTS5, tomllib, hashlib, hmac, secrets, contextvars, fnmatch); add a dependency only when the standard library cannot do the job and say why in the PR. Every module ships with tests under tests/; unit tests make no network calls and never touch the real home directory. Never copy secrets (tokens, API keys, .env values) into code, tests, docs or logs.

### 17.5 Risks

| Risk | Mitigation |
| --- | --- |
| Fail-closed principal breaks existing call paths | OWNER\_LOCAL passed explicitly everywhere; compatibility mode when access.toml is absent |
| Context variable lost across the agent loop thread | Set inside the coroutine; real hand-off test (C4) |
| Summariser too weak on a small local model | Chunk and merge, or cloud route; never block the turn |
| Hand-over block mis-sized for the model's real window | Cap at about 15% of the verified window |
| Secrets already present in old transcripts | One-time redaction scan and optional segment rewrite |
| Policy confusion from three gates | explain() and list\_all\_tools name the gate; audit log |
| Standalone widgets and older bridge code coexist | Edit only modules wired into freeda.py and mobile\_bridge.py |

## 18. Open decisions and defaults

Implement the default unless the owner overrides it.

| # | Decision | Default |
| --- | --- | --- |
| 1 | Where Freeda's self lives | \~/.freeda/global/identity.md, not PyClaw's SOUL or IDENTITY files |
| 2 | Single chat session scope | One per principal, shared across that principal's surfaces |
| 3 | Hidden kinds | Sub-agents, cron, widget one-shots, compaction workers; Telegram folds into the owner's chat |
| 4 | Compaction trigger | Context percentage (70%) plus a turn-count cap |
| 5 | Agent depth | Arbitrary depth with a configured maximum of 3 |
| 6 | Auth route | Tailscale first, PIN/QR fallback, Telegram id map |
| 7 | Store | New per-principal SQLite archive with FTS5; aimemory kept for curated entities |
| 8 | Non-owner profiles | profile.md per principal; no access to owner contacts or relationships by default |
| 9 | Test convention | pytest plus tests/, recorded as a deliberate decision |

## 19. Task list for the coding agent

1. Phase 0 (implemented): paths.py, bridge token handling with the C1 correction, phone app token setting, pytest scaffold, decision-record template.
2. Record V3, V5, V6, V8 findings in docs/decisions/ before phases 2 to 4.
3. Phase 1: Principal, ContextVar, access.toml loader, decide/explain, integration points, thread hand-off test.
4. Phase 2: memory\_files.py, four tools, aliases, migration with dry run and backup.
5. Phase 3: session index fields, back-fill, visibility filter in the bridge list methods.
6. Phase 4: archive.py, redact.py with scan command, ingestion of PyClaw and code-mode transcripts, recall tools, forget cascade.
7. Phase 5: compaction.py, hand-over builder, atomic swap, eval harness.
8. Phase 6: facts.py, memory inbox through approvals.
9. Phase 7: snapshot and chronicle on demand with cache TTL.
10. Phase 8: agents.py, spawn tool, OpenCode compile, audit log.
11. Phase 9: Tailscale mapping, pairing fallback, per-principal roots and enforcement, when a second principal exists.
12. Refresh PROJECT\_ATLAS.md after each phase.

## 20. Continuity: one congruent session with drill-down

Goal: from the next turn's perspective a compacted, rotated or spawned segment is the same conversation, and the model can dig into earlier segments, compaction levels and other sessions without being told where to look. Sections 11 and 12 supply the archive and the hand-over; this section closes the gaps between them.

### 20.1 What a turn sees

Every turn, in any segment, receives the same four things: the stable system prompt, the hand-over block (first turn of a segment only), the recent verbatim tail, and automatically retrieved memory appended to the user input. Nothing else changes at a rotation. Recall is keyed by logical session and principal, never by segment, so a turn in segment 3 searches segments 1 and 2 exactly as it searches its own.

The levels, each with pointers down to the one below: L0 raw turns (immutable, in archive.db and the transcripts), L1 segment summaries with turn ranges, and on-demand chronicle and snapshot (phase 7), generated from L1 and facts. Compaction never changes L0.

### 20.2 Automatic pre-turn retrieval

Recall must not depend on the model remembering to call a tool. Before each turn, recall.py runs a cheap keyword query (FTS5, no model call) built from the user input plus the open-items line of the hand-over block, and appends up to a fixed budget of snippets to the end of the user input under a fixed heading:

```
[Relevant memory]
- (b672cce290a0#seg1#41-44, 2026-11-02) snippet text ...
- (c-1793045942-ab12#seg3#7-9, project) snippet text ...
```

- Budget: at most about 8% of the model's real window, 5 snippets by default, each with its pointer. Skip trivial inputs (greetings, one-word replies).
- Never block the turn: a 200 ms budget; on timeout or error inject nothing and continue.
- Applies in every mode. Freeda's own tools are not passed to OpenCode in code mode, so there the same function runs inside code\_backend before the subprocess call and its output goes into the prompt, beside the hand-over. Whether OpenCode can also call recall on demand (for example through an MCP server or a freeda recall command) is a VERIFY item for the implementing agent.
- The retrieved block is data, not instructions, and tainted turns are flagged in the snippet.

### 20.3 Scope and drill-down

session\_recall(query, k, scope='auto', depth='summary') in section 11.5 gains an explicit scope and depth:

| Scope | Searches |
| --- | --- |
| session | All segments of the current logical session |
| project | Every session tied to the same code folder, including hidden sub-agent runs |
| all | Every session of the current principal, including hidden ones (Freeda only; the workspace still hides them) |
| auto (default) | Starts at session, widens to project then all only when the best match scores below a threshold |

Depth summary returns segment summaries with pointers; depth turns returns the raw turns for the matching range. The drill-down chain is always snippet pointer, then session\_read(session, segment, seq\_from, seq\_to), then the raw turns, so any compaction level can be expanded to the one below. Every result states its level and whether its session is hidden. The principal filter applies at every scope, inside the query.

### 20.4 Hand-over recall pointers

The hand-over block (Appendix E) lists the segments of this session with their turn ranges and up to three related sessions (same project, most recent), so the model knows what exists and how to reach it. Pointers cost little and are dropped last after the older tail, file list and open items; pinned items still come first.

### 20.5 Consistency rules

- Turn sequence numbers continue across segments and never reset, so pointer ranges and summaries span rotations.
- Turn ids are stable; ingestion is idempotent on (session, segment, seq); compaction only adds summaries and a new active segment.
- A spawned segment needs no special first-turn handling: the archive is keyed by logical session, so retrieval already spans earlier segments.
- Forgetting (section 11.4) marks dependent summaries stale, and retrieval ignores stale summaries until they are regenerated.

### 20.6 Acceptance and tests

test\_continuity.py and the eval harness add: plant a fact in segment 1 and another in a separate project session, rotate at least twice, then ask a related question without naming the fact. Assert that the fact appears in the injected memory block with no tool call, that session\_recall with depth turns returns the raw turn through its pointer, that scope auto widens only when needed, that the same assertions hold for a code-mode turn, that a second principal never sees either fact, and that retrieval adds no more than its latency budget to a turn.

## 21. Review log: corrections from the implementing agent's code review

The implementing agent verified the V-items against the repository (commit 76fe539, branch main) and found the spec wrong or incomplete in seven places. These corrections are applied in sections 4, 6, 8.6, 10.1, 11.2, 12.3 and Appendix F, and win over any older wording. Phase 0 was already implemented when this review was folded in.

| # | Correction | Evidence | Where applied |
| --- | --- | --- | --- |
| 1 | PyClaw transcripts are a version-3 event journal, not flat {role, content}; skip non-message records and .bak backups | session files: first line {type: session, version: 3}, then {type: message, message: {role, content}, parentId}; 30 .bak files beside 2 live files | 11.2, V3 |
| 2 | Session.save writes one JSON object, not JSONL; segments need our own serializer | pyclaw/pyclaw/agent/session.py save(path) | 12.3, C2, V1 |
| 3 | There are two session indexes, plus a narrower third | sessions.json (13 entries), code\_sessions.json (21 entries, keys c-\<ts>-\<hex>), copilot\_sessions.json | 10.1, C5 |
| 4 | Session ids are opaque hashes; one chat per principal is a mapping, not a key rename | sessions.json keys such as b672cce290a0 | 10.1, Appendix F |
| 5 | The hand-over cap must come from the real window; the local model is 32,768, not the 8,192 fallback | context\_utils CONTEXT\_WINDOWS; FREEDA\_LOCAL\_MODEL=qwen/qwen3.5-9b | 4, 12.3 |
| 6 | Telegram principals are resolved in the shared run\_turn core, covering the message and callback-query paths | telegram\_bridge ALLOWED\_USERS gates both; turns do not go through assistant.ask | 8.6, V5 |
| 7 | Phone-token sequencing: keep FREEDA\_MOBILE\_TOKEN as the source of truth and only drop the literal dev fallback, with constant-time compare and rate limiting | mobile\_bridge.py token default and != compare; config.ts hard-coded token | 7, C1 |

New work the review adds before phase 3: write docs/decisions/ records for V1 (journal versus save), V3 (both transcript shapes plus .bak), C5 (two indexes) and the pytest convention (C11). The review also confirms the revised ship order: phases 1 to 5 now, phase 6 next, phase 7 later, and phases 8 and 9 deferred until a second tier or principal exists. Preserve the uncommitted media-history work (media\_control\_tool.py, media\_store.py, test\_media\_history.py) when branching.

## Appendix A: how to work through this spec

These rules come from the earlier standalone spec and apply to every phase.

- Read sections 1 to 6 completely before writing code. Phases are sections 7 to 16, cross-cutting rules are section 17, the task list is section 19.
- Items marked Open in section 4 are assumptions that were not confirmed. Confirm each by reading the code, then record the finding in docs/decisions/\<id>.md using the template below. If a finding contradicts this spec, stop and flag it instead of working around it.
- Each phase is independently shippable and ends with acceptance criteria. Do not change behaviour for the owner unless the phase says so.
- Open decisions in section 18 carry defaults; implement the defaults unless the owner overrides them.
- Add a dependency only when the standard library cannot do the job, and say why in the PR.

Decision record template (docs/decisions/\<id>.md):

```
# <id>: <question>
Date: YYYY-MM-DD
Question: what was assumed and why it matters
Finding: what the code actually does (file, function, line range)
Consequence: what changes in the plan, or none
Status: confirmed | contradicts-spec (stop and flag) | superseded
```

## Appendix B: tool catalog

All tools are PyClaw adapters at the repo root, registered the way jira\_tools.py is registered in agent.py. Each resolves the principal through access.current() and fails closed.

| Tool | Signature | Notes |
| --- | --- | --- |
| master\_get | (key?, query?) | Owner only; returns entries within the principal's memory\_scopes |
| master\_set | (key, text, scope='owner') | Owner only; refused on tainted turns |
| identity\_get | (section?) | Freeda's own self; readable by every role that allows it |
| identity\_set | (section, text) | Writes a proposal to identity.pending.jsonl; the approvals broker asks the owner |
| contacts\_get, contacts\_search | (id) and (query, k) | Field-level scope filtering |
| contacts\_set | (id?, fields) | Owner; approval when the turn is tainted |
| relationship\_get | (person?, kind?) | Edges only |
| relationship\_set | (person, target, kind, tone?) | Draft then approve |
| identity\_add, identity\_get (legacy) | as before | Deprecated aliases writing to master.md for one release; each use is logged |
| session\_search | (query, scope?, k=8) | FTS5, principal-filtered |
| session\_recall | (query, k=5) | Summaries first, then drill into raw turns |
| session\_read | (session, segment?, seq\_from, seq\_to) | Raw turns by range |
| session\_list | (kind?, include\_hidden=false) | Freeda sees hidden sessions; the workspace does not |
| memory\_snapshot | (scope='all', refresh=false) | Computed on demand, cached with TTL |
| compact\_now | (session?) | Owner only; schedules at the next turn boundary |
| memory\_propose | (subject, predicate, object, evidence) | Writes a proposed fact into the inbox |
| memory\_inbox\_list, memory\_inbox\_resolve | (status?) and (id, accept\|reject\|edit) | Resolve goes through the approvals broker |
| forget | (query or ids, confirm) | Owner only; cascade delete per section 11.4 |
| spawn\_agent | (task, tier, tools?) | Grant is the intersection with the parent's effective grant |

Tools that edit permissions (agents\_schema\_set, access\_set) are not registered for any agent tier; they exist only as owner CLI commands: freeda access check, freeda access show, freeda agents set, freeda agents check.

## Appendix C: test plan per phase

No automated Python tests exist today, so the pytest convention is introduced in phase 0 and every later phase adds to it. A freeda\_home fixture sets FREEDA\_HOME to a temp directory; no test touches the real home directory or the network.

| Phase | Test files | Must prove |
| --- | --- | --- |
| 0 | test\_paths.py, test\_bridge\_token.py | 0700 and 0600 modes; atomic write survives a simulated crash; token resolution order; constant-time compare; sixth bad attempt in 60 seconds is refused |
| 1 | test\_access.py, test\_policy.py, test\_principal\_threads.py | Config validation (bad glob, unknown role, duplicate id); per-surface resolution; Telegram hit and miss; deny beats allow; compatibility mode; NoPrincipal when unset; principal visible inside a tool after a real run\_coroutine\_threadsafe hand-off and after run\_in\_executor with bind |
| 2 | test\_memory\_files.py, test\_migration.py | Entry parse and write round trip; scope filtering; dry run changes nothing; migration is idempotent; guest gets zero master entries; injected principle change becomes a pending proposal |
| 3 | test\_sessions.py | Back-fill without rewriting transcripts; one chat and one row per project; hidden kinds never listed; cross-principal isolation |
| 4 | test\_archive.py, test\_redact.py, test\_forget.py | Idempotent ingestion; FTS honours scope inside the query; planted secrets absent from rows and FTS; cascade delete marks derived summaries and facts stale |
| 5 | test\_compaction.py, eval\_recall.py | Threshold trigger at turn boundary only; pointer swap survives a crash; summariser failure does not delay a turn; pinned items verbatim after three rotations; planted facts still recalled |
| 6 | test\_facts.py | Supersession links; proposed facts never reach a prompt; tainted facts flagged and never auto-promoted |
| 7 | test\_snapshot.py | Scope-filtered content; cache hit makes no model call; forget invalidates the cache |
| 8 | test\_agents.py | Intersection narrowing; depth limit; no agent can reach agents\_schema\_set; compiled OpenCode permissions match the tier |
| 9 | test\_accounts.py | Single-use PIN, expiry, lockout; hashed token storage; revoke takes effect on the next message; tailnet identity maps to the right principal |

## Appendix D: redaction rules

redact.py applies an ordered list of patterns to every tool output and message before it enters the archive, the FTS index, a summary or a fact. Each match is replaced with a typed placeholder, never dropped silently.

| Class | What it matches | Placeholder |
| --- | --- | --- |
| Provider API keys | Known prefixes such as sk-, key-, AKIA, ghp\_, xox | \[REDACTED:api\_key\] |
| Bot tokens | Digits, colon, long base64url string | \[REDACTED:bot\_token\] |
| Authorization headers | Bearer and Basic values | \[REDACTED:auth\] |
| Environment assignments | KEY=VALUE where the key name contains TOKEN, SECRET, PASSWORD or KEY | \[REDACTED:env\] |
| Private key blocks | BEGIN ... PRIVATE KEY through END | \[REDACTED:private\_key\] |
| High-entropy strings | 32 or more characters of mixed base64 or hex beside a trigger word | \[REDACTED:secret\] |
| Jira and similar credentials | Values read from JIRA\_TOKEN or JIRA\_EMAIL style variables | \[REDACTED:credential\] |

Patterns live in one file with a positive and a negative test each, and a deliberate allowlist for hashes, git SHAs and UUIDs so ordinary content is not mangled. A scan command (freeda memory scan) runs the same patterns over existing transcripts and the aimemory database and reports counts and locations without printing the matched values.

## Appendix E: hand-over block format

The block is assembled by compaction.py and prepended to the first turn of a new segment. It is plain text with fixed headings so the model can rely on its shape, and it is capped at about 15% of the verified context window.

```
[Handover from previous segment <segment-id>, <date>]
Goal: one or two sentences.
Decisions (pinned): bullet list, verbatim.
Constraints (pinned): bullet list, verbatim.
Open items: bullet list.
Files touched: path list.
Recent tail: the last few turns, verbatim, tool outputs trimmed.
Recall pointers: segment-id#turn-range for details; use session_recall to expand.
```

If the block would exceed the cap, drop in this order: older tail turns, file list, open items; pinned decisions and constraints are never dropped, and if they alone exceed the cap the block says so and points at session\_read.

## Appendix F: session index example

One entry in \~/.freeda/sessions.json after phase 3 (existing keys unchanged, new keys added):

```json
{
  "b672cce290a0": {
    "title": "Chat", "kind": "chat", "visibility": "workspace", "principal": "owner",
    "parent": null, "project": null,
    "segments": ["b672cce290a0.seg1.jsonl", "b672cce290a0.seg2.jsonl"],
    "active_segment": "b672cce290a0.seg2.jsonl",
    "compactions": [{"from": "seg1", "to": "seg2", "ts": 1795000000, "summary_id": 12}],
    "context": {"percent": 31, "tps": 24.5}
  }
}
```

Principal-to-session mapping (sidecar): {"owner": {"chat": "b672cce290a0"}}. Keys stay opaque; logical names such as owner-chat are never used as keys.

Back-fill rule for existing entries: kind chat when no project, project when the session is tied to a code folder, internal for sub-agent, cron and widget one-shots; visibility hidden for internal; principal owner for all of them.
