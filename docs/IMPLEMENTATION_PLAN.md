# Freeda: Principals, Memory, Sessions & Agent Policy — Grounded Implementation Plan

Date: 2026-11-21 (rev 2)
Basis: `docs/Freeda Principals, Memory, Sessions and Agent Policy (Implementation Spec v3).md` ("the spec") plus first-hand verification of every V-item against the repository. Phase 0 is **implemented** (commit `21326b2`, branch `feat/freeda-hardening`).
Authority: this document is authoritative over both spec versions where they disagree; where the spec is right it is restated here with the code evidence attached.

> Scope guard: owner-only-first. `principal`, `scope` and `provenance` fields exist from day one and their enforcement paths are built and tested, but no UI is built for principals that do not exist. Non-owner identity (Tailscale / PIN / QR) is Phase 9 and deferred.

## 0. Verdict

The spec v3 is now the same plan I would build. It folds in all seven corrections raised in the earlier review (§21: journal transcripts, segment serializer, two indexes, opaque keys, hand-over sizing, Telegram `run_turn`, phone-token sequencing), so the factual disagreements are closed.

Two things changed versus my rev 1:

1. **New §20 "Continuity"** is a real addition and is the right one. It closes the gap between the archive (Phase 4) and compaction/hand-over (Phase 5): automatic pre-turn retrieval, scoped `session_recall` with drill-down, and recall pointers in the hand-over block. Build it **inside Phases 4–5**, not as a later phase.
2. **§21's closing note is partly stale.** It says to "preserve the uncommitted media-history work". That work is already committed and merged to `main` (`3989301` → merge `d861aff`), so nothing needs preserving.

Remaining amendments are small and listed in §2. Recommendation: build Phases 1–5 now (Phase 0 done), fold §20 into 4–5, and defer 6–9 as the spec says.

## 1. Verification status

### 1.1 V-items — resolved

All V-items are now recorded in the spec (§4, §21) and my independent checks against the code matched. The actionable facts (not restated in full here):

- **Transcripts (V3):** PyClaw `~/.pyclaw/sessions/*.jsonl` are a version-3 event journal — `record["message"]["role"|"content"]`, skip non-`message` records, skip `*.jsonl.<ts>.bak`. Code-mode `~/.freeda/conversations/*.jsonl` are flat `{ts, backend, role, content}`.
- **Serializers (V1/C2):** `Session.save()` writes one JSON object, not JSONL; write our own journal-style serializer for segments.
- **Indexes (C5):** extend `~/.freeda/sessions.json` **and** `~/.freeda/code_sessions.json` (keys `c-<ts>-<hex>`); `copilot_sessions.json` is a third, narrower index. Keys are opaque hashes — "one chat per principal" is a mapping, not a rename.
- **Window (§12.3):** configured `qwen/qwen3.5-9b` is 32,768 tokens, so 15% ≈ 4,915 and the existing 6,000-char `code_backend.handoff(max_chars=6000)` (`code_backend.py:536`) already fits.
- **Telegram (V5):** resolve/set the principal in the shared `mobile_bridge.run_turn` core, covering both message and callback-query paths.
- **C1 phone token:** shipped in Phase 0.

### 1.2 Phase 0 — built and verified

Commit `21326b2` on `feat/freeda-hardening`:

- `freeda_core/paths.py` — `home()`, `principal_root()`, `ensure_private_dir()` (0700), `write_private()` (atomic + 0600).
- `freeda_core/bridge_token.py` — `resolve_token()` (`FREEDA_MOBILE_TOKEN` → `state/bridge_token`), constant-time `token_matches()`, `RateLimiter` (5/60 s → 5 min), `create_token_command()`.
- `mobile_bridge.py` — dev-token fallback removed, refuses to start without a token, constant-time auth, per-address rate limit, token no longer logged.
- Expo app — reads `EXPO_PUBLIC_GATEWAY_TOKEN`/`_URL` instead of the hard-coded token, guards the connect path, README documents it.
- Test scaffold — `pytest.ini`, `requirements-dev.txt`, `tests/conftest.py` (`freeda_home` fixture), `docs/decisions/` template + C11.

Verified: `pytest` 21 passed; no-token startup refuses and returns without binding; `tsc --noEmit` clean; `test_telegram_bridge.py` and `test_media_history.py` still report `FAILURES: none`.

### 1.3 §20 Continuity — grounded

The new section depends on Phase 4 (`archive.py`, `recall.py`) and Phase 5 (`compaction.py`). Grounding:

- **Pre-turn retrieval** is a new step in the turn lifecycle. The hook already exists at `assistant.ask` (`assistant.py:249` → `:265` → `:284`), and the plan already edits that seam in Phase 1. For **code mode** the retrieval must run in `code_backend` before the `opencode run --session` subprocess, beside the existing hand-off (`code_backend.py:536` `handoff(max_chars=6000)`).
- **VERIFY resolved — can OpenCode call recall on demand?** Not today. Code mode drives OpenCode as a non-interactive subprocess (`opencode run --session`) behind `PermissionProxy` (`opencode_permissions.py`); no Freeda recall tool is exposed to it. Options, cheapest first: (a) **inject only** (the §20.2 block) — recommended for Phases 4–5; (b) expose recall as an MCP server (the repo already wires MCP servers in `mcp.json`); (c) a `freeda recall` CLI the model can invoke. **Chosen and implemented in Phase 4: (a) injection only** (`docs/decisions/0009-*.md`); the MCP/CLI options are revisited after Phase 5.
- **Drill-down** needs `session_read(session, segment, seq_from, seq_to)` and `session_recall` gaining `scope`/`depth`; the archive already stores `(session, segment, seq)` and `summaries` has the `stale` flag that §20.5 relies on.
- **Budgets (§20.2):** ≤ 8% of the model's real window, 5 snippets default, 200 ms soft budget, skip trivial inputs, never block the turn.

## 2. Corrections still to apply

Most of rev 1's corrections are now folded into the spec. What remains:

1. **Continuity placement (§20).** Add it to the phase table and the task lists, in Phase 4 (retrieval + scoped recall + `session_read`) and Phase 5 (hand-over recall pointers + consistency rules + `test_continuity.py`).
2. **`session_recall` signature drift.** §20.3 gives it `scope`/`depth`; Appendix B still shows `session_recall(query, k=5)`. Implement the §20.3 signature and treat Appendix B as stale.
3. **Session-id packing for pointers.** §20.2 examples use `<sid>#seg<N>#<from>-<to>`; keep that exact format so pointers are parseable.
4. **New decision records** before Phase 3: `V1` (journal vs `save`), `V3` (both transcript shapes + `.bak`), `C5` (two indexes), plus the OpenCode-recall choice from §1.3.

## 3. Phase order

| Phase | Name | Depends on | Status |
| --- | --- | --- | --- |
| 0 | Hardening + test scaffold | — | **Implemented** (`21326b2`) |
| 1 | Principal + access resolver + `policy.decide` | 0 | Ships now |
| 2 | Markdown memory split + migration | 1 | **Implemented** (`1843d48`) |
| 3 | Session model + visibility | 1 | **Implemented** |
| 4 | Archive + recall + redaction + forgetting **+ pre-turn retrieval + scoped recall** | 1, 3 | **Implemented** (`d966dde`+1) |
| 5 | Compaction + hand-over **+ recall pointers + consistency** | 4 | **Implemented** |
| 6 | Facts + memory inbox (unified store per §13.4) | 4, 5 | **Implemented** |
| 7 | Chronicle + snapshot on demand | 4, 6 | **Implemented** |
| 8 | Agent policy + spawn | 1 | **8a done** (§15.1–15.2); spawn + OpenCode compile (8b) later |
| 9 | Identity for non-owners (Tailscale / PIN / QR) | 1, 8 | Deferred |

Do not start phase N+1 until N's acceptance criteria pass. Phases 4 and 5 are the same bounded-work estimate with continuity folded in; if it grows, split §20 into a "Phase 4b" rather than pushing it later.

## 4. Schemas (grounded)

### 4.1 `archive.db` (per principal) — Phase 4

```sql
CREATE TABLE turns (
  id INTEGER PRIMARY KEY, session TEXT, segment TEXT, seq INTEGER,
  role TEXT, source TEXT,                 -- user | assistant | tool:<name> | summary
  ts INTEGER, scope TEXT DEFAULT 'owner', tainted INTEGER DEFAULT 0,
  content TEXT, redacted INTEGER DEFAULT 0, deleted_at INTEGER);
CREATE VIRTUAL TABLE turns_fts USING fts5(content, content='turns', content_rowid='id');
CREATE TABLE summaries (
  id INTEGER PRIMARY KEY, session TEXT, segment TEXT,
  turn_from INTEGER, turn_to INTEGER, body TEXT, structured_json TEXT,
  created INTEGER, stale INTEGER DEFAULT 0);
CREATE TABLE sources (derived_kind TEXT, derived_id INTEGER, turn_id INTEGER, note TEXT);
CREATE TABLE facts (                        -- Phase 6 (§13.4 build brief)
  id TEXT PRIMARY KEY, kind TEXT NOT NULL DEFAULT 'fact', text TEXT NOT NULL,
  subject TEXT, predicate TEXT, object TEXT,
  scope TEXT NOT NULL DEFAULT 'owner', project TEXT,
  status TEXT NOT NULL DEFAULT 'active', confidence REAL DEFAULT 0.8,
  salience REAL DEFAULT 0.5, created INTEGER, updated INTEGER,
  last_used INTEGER, use_count INTEGER DEFAULT 0, shown_count INTEGER DEFAULT 0,
  expires INTEGER, superseded_by TEXT, tainted INTEGER DEFAULT 0,
  trigger TEXT, repeat INTEGER DEFAULT 0);
CREATE VIRTUAL TABLE facts_fts USING fts5(text, content='facts', content_rowid='rowid');
CREATE TABLE fact_events (ts INTEGER, fact_id TEXT, event TEXT, detail TEXT);
```

The long-term store is **these `facts` tables inside `archive.db`**, not a second database (§13.4, decision `0030`). Only `status='active'` rows reach retrieval.

Per-principal DB ⇒ a guest query cannot reach owner rows. Within a root, `scope` and `tainted` are applied **inside the FTS query**. `(session, segment, seq)` is the uniqueness key for idempotent ingestion. Recall is keyed by **logical session**, so a turn in segment 3 searches segments 1–2 identically (inputs to §20).

### 4.2 `sessions.json` extension — Phase 3

Existing keys unchanged; add on the same entry (`set_title(**extra)` carries them with no migration):

```json
{
  "b672cce290a0": {
    "title": "Chat", "kind": "chat", "visibility": "workspace",
    "principal": "owner", "parent": null, "project": null,
    "segments": ["b672cce290a0.seg1.jsonl", "b672cce290a0.seg2.jsonl"],
    "active_segment": "b672cce290a0.seg2.jsonl",
    "compactions": [{"from": "seg1", "to": "seg2", "ts": 1795000000, "summary_id": 12}],
    "context": {"percent": 31, "tps": 24.5}
  }
}
```

Principal→session mapping lives in a small sidecar, e.g. `{"owner": {"chat": "b672cce290a0"}}`, never in key names. Back-fill: `kind` = `chat` if no project, `project` if tied to a code folder (from `code_sessions.json` `folder`), `internal` for sub-agent/cron/widget; `visibility` = `hidden` for internal; `principal` = `owner`.

### 4.3 Memory file entry — Phase 2

```markdown
## Entry title
<!-- id: e_8f3a1c  scope: owner  updated: 2026-11-21  source: turn:owner-chat.seg2#41-44 -->
Body text.
```

Scopes: `owner`, `all`, `role:<name>`. `memory_files.py` is the only parser/writer; loaders return only entries the principal's `memory_scopes` allow, before anything reaches the model.

### 4.4 `config/access.toml` and `config/agents.toml`

As in spec §8.2 / §15.1. Validate at load; refuse to start on bad glob, unknown role, duplicate id, unknown key. `access.toml` absent ⇒ documented owner-only compatibility mode.

## 5. Module layout and integration hooks

New package `freeda_core/`: `paths.py` ✅, `access.py`, `policy.py`, `taint.py`, `redact.py`, `memory_files.py`, `sessions.py`, `archive.py`, `recall.py`, `facts.py`, `compaction.py`, `agents.py`, `accounts.py`, `audit.py`. Adapters stay at the repo root (`memory_file_tools.py`, `recall_tools.py`, `agent_spawn_tools.py`), registered the way `jira_tools.py` is (`agent.py:18` import, `discover_tools` `:121`).

Verified integration points to edit (thin edits only):

| Hook | File:line | Change |
| --- | --- | --- |
| Tool discovery | `agent.py:121` / `:150` | Filter through `policy.decide` before the agent sees the list |
| Mode allowlist | `context.py:353` `combined_tools` | Gate 1 of `decide` reads this; do not duplicate the lists |
| Turn entry | `assistant.py:249` `ask(source)` → `:265` `live_turn.begin` → `:284` `surface.claim` | Resolve principal; set inside the coroutine; run **pre-turn retrieval** (§20.2) here before the model call |
| Client | `local_qwen_client.py:2989` `achat` / `:3039` `chat` | Accept principal; `with access.use(...)`; filter tools |
| Code mode | `code_backend.py:536` `handoff(max_chars=6000)` | Inject the retrieval block beside the hand-off, before `opencode run` |
| Mobile bridge | `mobile_bridge.py:910` `run_turn`, `:1255`/`:1273`/`:1341` | Principal on the socket; token compare/rate limit ✅ in Phase 0 |
| Telegram | `telegram_bridge.py:43`, `:374`, `:408` | Map id→principal in `run_turn`; gate both entry points |
| Approvals | `approvals.py:337` `request_approval` | Reused for identity/relationship edits and the inbox |
| Draft→approve precedent | `skill_tools.py:67`, `:444` | Model for the memory inbox |
| Session index | `freeda_sessions.py:197` `set_title(**extra)`, `:208` `set_context` | Carry the new fields without migration |
| Tool catalog display | `meta_tools.list_all_tools` | Name the denying gate/reason via `policy.explain` |
| Identity consumers | `email_recipients.py`, `email_signature.py:44`, `skill_tools.py:25/581` | Point at the new paths; keep behaviour identical |

## 6. Phase task lists, acceptance and tests

Test convention: pytest + `tests/` (C11), every test uses the `freeda_home` fixture, no network, never touches the real home.

**Phase 0 — hardening + scaffold. ✅ DONE.** `paths.py`; bridge token resolution/compare/rate limit; app token setting; `pytest.ini`, `requirements-dev.txt`, `tests/conftest.py`; `docs/decisions/` + C11. Acceptance met and verified (§1.2). Deviation from spec: the app uses `EXPO_PUBLIC_*` build-time env vars rather than a runtime settings UI (no new native dependency); recorded as a Phase 0 note.

**Phase 1 — principal + resolver.** `Principal`, `_current` ContextVar, `access.use/current/bind`, `access.resolve_principal`, `policy.decide/explain`, compatibility mode. Thread test through the **real** `run_coroutine_threadsafe` hand-off and `run_in_executor` + `bind`.
Accept: no `access.toml` ⇒ desktop unchanged; sample config ⇒ guest sees only allowed tools and `list_all_tools` explains each block; any store call without a principal raises `NoPrincipal`. `test_access.py`, `test_policy.py`, `test_principal_threads.py`.

**Phase 2 — markdown split. ✅ DONE.** `memory_files.py` (the only parser/writer for `master.md`, `contacts.md`, `relationships.md`, `global/identity.md`), the entry format with per-entry scope and scope-filtered loaders, the injection-resistant proposal queue, `memory_file_tools.py`, the dry-run/backed-up/idempotent `migrate_memory.py`, logged deprecated aliases for `identity_add`/`identity_get`, and updated callers (email modules read via `memory_files` with a legacy fallback). Two deviations, both recorded: Freeda's self tools are named `self_get`/`self_set` to avoid colliding with the kept `identity_*` aliases (`docs/decisions/0005`), and contacts keep the legacy record format with whole-file owner scope for one release (`docs/decisions/0006`).
Accept: dry-run changes nothing; real run reversible (backup); `email_recipients`/`email_signature` output identical; guest gets zero `master.md` entries; an injected "change your principles" becomes a pending proposal. `test_memory_files.py`, `test_migration.py`.

**Phase 3 — session model + visibility. ✅ DONE.** `freeda_core/session_model.py` (the kind/visibility vocabulary, per-entry defaults, internal-run classifier, principal→session sidecar, visibility filters); both indexes back-filled on load (`freeda_sessions.py`, `code_backend.py`) — entries are created for untitled transcripts and fields filled, but a transcript is never rewritten; one chat per principal via `session_principals.json` (canonical = active `shared_chat.json` → binding → newest), the rule applied as a listing filter so an explicitly hidden chat is never promoted (decision 0007); one project session per folder; filtering at `freeda_sessions.list_sessions` and `weave_code_conversations`, which both the workspace and the mobile bridge call.
Accept: back-fill adds fields without rewriting transcripts; workspace shows one Chat + one row per project; hidden kinds never listed; principal isolation. `test_sessions.py`.
Deferred to Phase 5: stitching a chat across rotated segments by compaction records (`open_session` still opens the active segment); hidden sessions stay on disk for Phase 4 recall.

**Phase 4 — archive + recall + redaction + forgetting + pre-turn retrieval. ✅ DONE.** `freeda_core/archive.py` (single writer, idempotent journal-aware ingestion, per-principal `archive.db`, FTS5 triggers, `FREEDA_ARCHIVE=0`), `freeda_core/redact.py` + `python -m freeda_core.archive scan`, `freeda_core/recall.py` (§20.2 automatic retrieval + §20.3 scoped `session_recall`/`session_read`), `recall_tools.py` (takes over `session_search`/`session_recall`/`session_read`/`session_list`), `freeda_core/audit.py`, and cascade forgetting with `sources` provenance. §20.2 is wired at `assistant.ask` (chat) and `local_qwen_client._run_opencode` (code, beside the hand-over); recall tools are in the chat/plan allowlists. Decisions `0008` (store/redaction/forget) and `0009` (injection-only + scope/depth).
Accept: planted fake key absent from rows and FTS; forget removes it everywhere and marks dependants stale (audit by id/count); guest query returns zero owner rows; retrieval injects the right snippet with no tool call, within the latency budget, and returns nothing for trivial input. `test_archive.py`, `test_redact.py`, `test_forget.py`, `test_continuity.py` (first half). Verified: `pytest` 117 passed (was 87); harnesses `FAILURES: none`.

**Phase 5 — compaction + hand-over + continuity. ✅ DONE.** Trigger at 70% at a turn boundary; cheapest-first procedure; pinned items verbatim; atomic pointer swap (temp + `os.replace`); hand-over capped from the verified window and carrying **recall pointers (§20.4)**; capture OpenCode's own compaction; sequence numbers continue across segments (§20.5).
Accept: eval harness (plant facts → ≥3 rotations → assert recall with no tool call); summariser failure doesn't delay a turn; swap survives a crash; pinned constraints survive verbatim; stale summaries ignored until regenerated. `test_compaction.py`, `test_continuity.py` (second half), `eval_recall.py` (11/11). Verified: `pytest` 140 passed (was 121); harnesses `FAILURES: none`; `scripts/eval_recall.py` `OK: 11/11`. Decision `0010`.

**Phase 6 — facts + memory inbox. ✅ DONE.** §13.4 build brief executed as a reconciliation, not greenfield: the long-term store (`freeda_core/mem.py`) now lives in the principal's **`archive.db`** (`facts` / `facts_fts` / `fact_events`, provenance in the shared `sources` table with `derived_kind='fact'`), not a second `memory.db`. `archive.py` owns the schema, a one-time idempotent fold of a pre-existing `memory.db`, and cascades a source-turn forget to `status='stale'` on its dependent facts. Retrieval (`retrieve.candidates`) is **active-only**, so a proposed/rejected/stale/superseded fact never reaches a prompt. Accepting an inbox proposal promotes a durable fact into `master.md`/`contacts.md` through `memory_files.write_entry` with a `fact:<id>` source pointer; a **tainted** fact is queued as a proposal instead, never committed. Every approve/reject/supersede/forget writes an audit record by id and count.
Accept: supersession returns only the active value with history reachable; a proposed fact is absent from prompts and retrieval; a tainted fact is never auto-promoted; forgetting a source turn marks dependants stale; a guest gets zero owner facts; eval case (plant → contradict → compact twice → newest value recalled with no tool call). `tests/test_facts.py` + updated `test_retrieve.py`, `scripts/eval_memory.py` (37/37). Verified: `pytest` 498 passed (was 489); `scripts/eval_recall.py` 11/11. Decision `0030`.

**Phase 7 — chronicle + snapshot on demand. ✅ DONE.** `freeda_core/snapshot.py` builds a cross-session overview from the reader's **active, non-tainted** facts and **non-stale** summaries, cached per principal in `<principal_root>/snapshots.json` with a TTL (`FREEDA_SNAPSHOT_TTL`, default 1h). Each entry records the `fact_ids`/`summary_ids` it was built from, so `snapshot.invalidate` is **exact**: `mem.accept`/`reject`/`supersede`/`forget` and `archive.forget`/`mark_stale` evict only the entries that named a changed id. Scope filtering reuses the Phase 6 query filter for facts and a new `archive.summary_scopes` for summaries, so a non-owner snapshot cannot contain owner-scoped material. A cache hit makes no model call; an id change returns a safe pointer list rather than stale text; a TTL-only expiry serves the (still accurate) body marked stale while a background refresh runs; output is capped to `compaction.handover_cap`. Tools `memory_snapshot` and `project_chronicle` live in `memory_tier_tools.py` (per the Phase 7 brief).
Accept: a non-owner snapshot has no owner-scoped content; a cache hit costs no model call; a forget, a supersession and a rejection each invalidate the affected snapshot; a snapshot built before a forget no longer contains the forgotten fact; the output fits the hand-over budget. `tests/test_snapshot.py` (12 tests) + `archive.summary_scopes`; `scripts/eval_memory.py` gains four §14 checks (41/41). Verified: `pytest` 513 passed (was 501); `scripts/eval_memory.py` 41/41; `scripts/eval_recall.py` 11/11. Decision `0031`.

**Model registry + roles (a new workstream, not in the plan). ✅ DONE.** `freeda_core/models.py` is one small place for what each model is (`endpoint`, `tools`, `vision`, `cost_in`/`cost_out`, `speed`, `window`) and which model serves each role (`main`, `fast`, `deep`, `utility`, `vision`, `code`). A role resolves through `brains.chain` (tiers still inherit), and `pick(role)` returns the first candidate whose endpoint has a wired adapter — a model needing a not-yet-written Responses adapter is skipped, not mis-called. `compaction._window` defers to `models.window` (registry value, else `context_utils`, else conservative); `compaction._default_summariser` and the snapshot tools route through the `utility` role (`models.utility_summariser()`); extraction records the same role as `extract.EXTRACTION_ROLE` (rule-based today). `should_compact`/`note_context` gain an absolute ceiling (`FREEDA_COMPACT_ABS_TOKENS`, default 120,000; `0` off) so a 1M-token window compacts on live size, not at ~700k. The Luna family is registered with `endpoint="responses"`, `available=False`; the Responses API adapter is the recorded next step. Verified: `pytest` 535 passed (was 517); `scripts/eval_memory.py` 41/41; `scripts/eval_recall.py` 11/11. Decision `0032`.

**Phase 8a — agent policy and narrowing (§15.1–§15.2). ✅ DONE.** §15 is split: **8a** is the `config/agents.toml` schema and the narrowing algebra; **8b** is the spawn tool and the OpenCode permission compile (§15.3), deferred. `freeda_core/agents.py` loads and validates the tier file (cached like `access.toml`), builds a depth-0 root grant, and computes a child grant as the intersection of its tier inside the parent's grant. `AgentGrant` carries its whole ancestry and `allows(tool)` checks itself *and every ancestor*, so a sub-sub-agent cannot call a tool its parent lacks even when its own tier allows it — the §15 acceptance — without trusting pattern algebra. Tools that edit permissions or the file (`SELF_ESCALATION`) are stripped from every tier, `spawn` refuses past `max_depth`/a spent budget with the gate named, memory scopes intersect, and a sub-agent's approvals are always `"bubble"`. `policy.decide` gate 4 surfaces the grant's `denial_reason`. Tests `tests/test_agents.py` (16). Verified: `pytest` 551 passed (was 535); `scripts/eval_memory.py` 41/41; `scripts/eval_recall.py` 11/11. Decision `0033`.

**Phase C1 — code mode as coding agents (spec §22, step C1). ✅ DONE.** The three inline code-mode paths (`_run_opencode`/`_run_codex`/`_run_copilot` in `local_qwen_client.py`) are extracted, moved verbatim, into `freeda_core/coding_agents/` behind one `CodingAgent` Protocol (`run`/`cancel`/`capabilities`; `CodeTask`/`CodeResult`/`Capabilities`). `_run_code` dispatches through `coding_agents.adapter_for` and returns the adapter's dict unchanged, so timeouts, retries, timeout carry-over, account rotation, usage recording, hand-off, OpenCode recall injection and event normalization are preserved. Every event now carries the reserved `parent_call_id`/`agent`/`child_session` slots (default `None`; nothing consumes them). `agent.stream_opencode` passes `FREEDA_PRINCIPAL`/`FREEDA_TIER` to the child for logging only, and `copilot_agent.DEFAULT_DENY_PERMISSIONS` default-denies the seven permission kinds Freeda never grants (`custom-tool`, `extension-env-access`, `extension-management`, `extension-permission-access`, `hook`, `memory`, `workflow`) even under `FREEDA_COPILOT_PERMISSIONS=auto` — the one intentional behaviour change. `FREEDA_CODE_NATIVE` (default `0`) is defined and read but **not branched on**; the existing path stays live. Pre-checks 0a–0c: the installed `.venv` PyClaw is the runtime one (vendored `pyclaw/agent/` is broken/unused), its `AgentTool` has no per-tool timeout/cap or progress channel, OpenCode cancel kills the `run` child (no server abort), and the mobile bridge has no Codex/Copilot watcher outside `assistant.ask`. Tests `tests/test_coding_agents.py` (23). Verified: `pytest` 574 passed (was 551); `scripts/eval_memory.py` 41/41; `scripts/eval_recall.py` 11/11. Decision `0034`.

**Phase C2 — native code mode behind `FREEDA_CODE_NATIVE=1` (spec §22, step C2, OpenCode only). ✅ DONE.** With the flag set, a code turn runs on PyClaw's own loop instead of OpenCode's private tool loop: `_resolve` keeps code on the PyClaw route with the native toolset, `context.combined_tools("code")` returns `NATIVE_CODE_TOOLS` (direct tools + `code_task` family + memory/recall/skills/working) and `_candidate_provider` lets a non-OpenCode code candidate run directly. The heavy lifting is a **sub-agent**: new `freeda_core/codetools.py` is a `ProjectRoot` jail (realpath, `..`/symlink escapes, no `.git` or secret writes, byte caps) with read-only `code_read`/`code_search`/`code_diff`/`git_status` and an approval-gated `code_patch` (unified diff, `git apply`, never a shell); new `code_task_tools.py` adds `code_task`/`code_status`/`code_cancel`, which build a `CodeTask` with a phase-8a narrowed grant and a `:code_task` sub-agent principal, record HEAD/dirty state, refuse a second concurrent task on the same tree, wall-clock-timeout the run, stream events through `live_turn` with `parent_call_id`/`agent`/`child_session`, and on cancel/timeout call `adapter.cancel()` **and** interrupt the session server-side. Pre-check 0a found `opencode run` attaches to OpenCode's shared background service, so killing the child does **not** stop server work; new `freeda_core/opencode_abort.py` posts `POST /api/session/{id}/interrupt` (URL from `opencode service status`, Basic auth reused from `opencode_permissions`) — implemented before anything else, and called only by `code_task`, so flag-0 is untouched. A run that used a network/MCP tool returns a **tainted** result and sets the process taint flag so long-term memory writes queue. **Flag 0 is byte-identical to C1**: `combined_tools("code")` is `[]`, `_resolve` returns the OpenCode route, `_prime_native_code_tools` and the `_code_task_emit` wiring are no-ops, and no retry/timeout change applies. Tests `tests/test_code_native.py` (43). Verified: `pytest` 617 passed (was 574); `scripts/eval_memory.py` 41/41; `scripts/eval_recall.py` 11/11. Decision `0035`.

**Phase C3 — all three backends on the native `code_task` path (spec §22, step C3). ✅ DONE.** `code_task` now takes `agent=` (`opencode`/`codex`/`copilot`/`auto`; `backend` stays an alias) and every backend runs through the same sub-agent path: `CodeTask` carries the narrowed grant plus per-task `max_tokens`/`max_cost`, and `code_task_tools` threads them into each attempt. **Codex** compiles the grant to its sandbox (`read-only`, or `workspace-write` when the grant can write) and `on-request` approvals, keeps `CODEX_HOME`/account rotation unchanged, stops a turn at a token cap from reported `thread/tokenUsage/updated` (`last.totalTokens`) by sending `turn/interrupt`, and reports a grant-denied approval as `needs_approval`. `danger-full-access` is never derived from a grant. **Copilot** consults the grant for every one of the 12 permission kinds: a denial rejects and records the request (reported as `needs_approval`), an allowed ask goes to the broker with the grant lineage as the `chain` label, the seven unhandled kinds stay default-deny, `FREEDA_COPILOT_PERMISSIONS=auto` and the no-UI read auto-approve only apply without a grant, and a no-UI native run denies an ask; a `max_cost` cap reads reported `assistant.usage.cost` and aborts the session. Both adapters track their in-flight `submit` future so `cancel()` is a real stop (pre-check 0a: Codex `turn/interrupt` verified live — `sleep 60` reclaimed in ~6 s; Copilot `session.abort()` covered by a fake because the account is out of quota). `auto` tries the selected backend first, then the remaining installed backends in `BACKENDS` order, and moves to the next agent on a quota/usage-limit failure **only before any tool ran**. Flag-0 payloads stay byte-identical: every new key is gated on a grant or a reported cap. Pre-checks 0b/0c: Codex event names and Copilot's 12 permission kinds confirmed, and only OpenCode injects recall (the native orchestrator retrieves before `code_task`, so there is no double injection). Tests `tests/test_code_native_c3.py` (36: grant→sandbox/permission mapping, needs_approval, token/cost caps, cancel, quota rotation, taint, one-task-per-tree across agents, plus a native-mode eval with fake Codex/Copilot in a scratch repo). Verified: `pytest` 653 passed (was 617); `scripts/eval_memory.py` 41/41; `scripts/eval_recall.py` 11/11. Decision `0036`.

**Phase C4 — worktree isolation and the single approved re-run (spec §22, step C4). ✅ DONE.** `code_task` gains `isolation` (`inplace` default, `worktree`). With `worktree` the task runs on a throwaway git worktree of the selected folder at HEAD on a `freeda/ct-<id>` branch: `CodeTask.cwd` carries that path to all three adapters (which otherwise keep `code_backend.workdir()`/`folder()`), a clean worktree is removed automatically, one that changed is kept and its path/branch/diff are reported for review, and a non-git folder is refused rather than edited in place. The default stays `inplace`, so C3 behaviour and the flag-0 path are untouched. The other half is the re-run: when a task returns `needs_approval`, `_maybe_rerun` asks the owner once (only when a UI sink exists and the tree is still unchanged) whether to re-run allowing the denied tool; on approval the task re-runs **once** with `approved_tools=(tool,)`, and Codex's `_decide` / Copilot's `_on_permission` approve exactly that tool and nothing else — never the whole grant. A run that already used a tree-changing tool (`task.mutated`, from `MUTATION_MARKERS`) is not re-run, Copilot's seven unhandled kinds stay default-deny even if named, and `code_task_end`/`code_task_start` audit the rerun, the approved tools and the isolation. Tests `tests/test_code_native_c4.py` (15). Decision `0037`.

**Phases 8–9** per spec §13–§16 and Appendix C, deferred as in §3.

## 7. Open decisions — defaults and recommendation

| # | Decision | Spec default | My recommendation |
| --- | --- | --- | --- |
| 1 | Freeda's self location | `~/.freeda/global/identity.md` | **Adopt** (avoids APFS clash with PyClaw `IDENTITY.md`) |
| 2 | Chat session scope | One per principal, shared across surfaces | **Adopt** |
| 3 | Hidden kinds | Sub-agents, cron, widget one-shots, compaction workers; Telegram folds into owner chat | **Adopt** |
| 4 | Compaction trigger | 70% + turn cap | **Adopt** (70→30, big steps) |
| 5 | Agent depth | Arbitrary depth, max 3 | **Adopt**, Phase 8 deferred |
| 6 | Auth route | Tailscale first, PIN/QR fallback, Telegram map | **Adopt**, deferred to Phase 9 |
| 7 | Store | New per-principal SQLite FTS5; aimemory kept | **Adopt** |
| 8 | Non-owner profiles | `profile.md` per principal | **Adopt** |
| 9 | Test convention | pytest + `tests/` | **Adopt** (done in Phase 0) |
| 10 | **(new)** Pre-turn retrieval budget | ~8% window, 5 snippets, 200 ms | **Adopt**; measure on the local model before trusting the % |
| 11 | **(new)** Can OpenCode call recall on demand | open | **Injection only** for 4–5; revisit MCP/CLI later (§1.3) |
| 12 | **(new)** `scope='auto'` widening threshold | open | Start at a fixed FTS score floor; make it a config value, tune with `eval_recall.py` |

## 8. Risks and mitigations

| Risk | Mitigation |
| --- | --- |
| Ingestion mis-parses PyClaw's journal format | Journal-aware parser (§1.1) + a test against a real transcript sample; skip `*.bak` |
| `Session.save` (JSON) confused with the journal (JSONL) | Own serializer for segments (C2) before writing rotation |
| Two indexes drift | Extend both, test cross-index back-fill (Phase 3) |
| Fail-closed principal breaks existing paths | `OWNER_LOCAL` passed explicitly everywhere; compatibility mode when `access.toml` absent |
| ContextVar lost across the agent loop thread | Set inside the coroutine; real hand-off test |
| Hand-over block mis-sized | Size from `CONTEXT_WINDOWS` per model (local = 32,768) |
| Secrets already in old transcripts | One-time redaction scan (report counts, never values) |
| **(new)** Pre-turn retrieval slows or blocks a turn | 200 ms soft budget; inject-or-skip; measure latency in `test_continuity.py` |
| **(new)** Retrieval leaks another principal's rows | Principal filter + scope applied **inside** the FTS query; second-principal assertion in tests |
| **(new)** Stale summaries surface wrong facts after forgetting | Summaries marked `stale`; retrieval ignores stale rows |
| **(new)** Pointer format drifts between producer and consumer | Freeze `<sid>#seg<N>#<from>-<to>`; round-trip test |

## 9. Immediate next steps

1. Reconcile the two spec nits in review (§2): get §20 into the phase table, and treat Appendix B's `session_recall(query, k=5)` as stale. (These are doc edits to the spec; note them rather than editing the spec unless asked.)
2. Write `docs/decisions/` records for `V1`, `V3`, `C5`, and the OpenCode-recall choice.
3. Build **Phase 4** next on `feat/freeda-hardening`: the archive, recall, redaction and forgetting, plus §20 pre-turn retrieval and scoped recall (Phases 0–3 are done).
4. Fold §20 into Phase 4/5 as described; keep `test_continuity.py` green.
