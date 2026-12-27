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

**Phase C5a — archive ingestion of native code-task runs (spec §22, step C5, first slice). ✅ DONE.** §22 C5 is "archive ingestion, nested timeline, session listing from the session model, retire the log and handoff"; this slice is the first of those. A native `code_task` wrote nothing to `archive.db` (it streamed events to the live turn and recorded an audit row only), so recall could not see what a task did. New `archive.ingest_subagent` registers the run as a **hidden** session (`kind=internal`, `visibility=hidden`, `parent=<spawning session>`, `principal=<owner>`) through `freeda_sessions.patch`, then ingests its rows idempotently with the existing single writer, so they are redacted and FTS-indexed like any other turn. `code_task_tools` keeps a compact tool-event log, records the spawning session as the parent (the live turn's `_current_turn_session.session_id`, else the principal's chat session), and `_finish_task` (the normal, cancelled and worktree-error exits) audits then ingests; the rows are the brief, one `tool:<name>` turn per tool event and the outcome, all carrying the run's taint, written to the **parent** principal's archive under session `code-<task-id>` (the derived `<owner>:code_task` principal would have been a separate database). `archive.search` reaches the run and marks it hidden, so it is recallable but never listed. Every step is best-effort and `FREEDA_ARCHIVE=0` disables it; the flag-0 path is untouched because `code_task` is only registered under `FREEDA_CODE_NATIVE=1`. Tests `tests/test_code_native_c5.py` (8). Verified: adjacent suites green; `eval_memory` 41/41; `eval_recall` 11/11. Decision `0038`. **C5 still open:** the nested timeline (§22.7), listing code sessions from the session model, and retiring `code_backend`'s conversation log and handoff.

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

---

## 22. Code mode on PyClaw: coding agents as sub-agents (Phase 15 design)

Status: design, grounded in two read-only investigations of the repo (the survey and the C0 probe round). Nothing here is built. It depends on phase 8a (policy and narrowing, built) and builds the part of phase 8b (spawn lifecycle and policy compile) that coding agents need first.

### 22.1 Goal and what the investigations found

Goal: PyClaw runs every mode, including code. OpenCode, Codex and Copilot become coding agents that PyClaw calls as sub-agents, so tool gating, approvals, memory, recall, audit and taint behave uniformly. The base model is not a constraint, so the orchestrator can be a frontier model.

Findings that shape the design:

- Code mode is a router label today. context.combined_tools gives code no Freeda tools, and the turn is dispatched to _run_opencode, _run_codex or _run_copilot in local_qwen_client.py.
- The runtime PyClaw is the installed package (.venv site-packages, pyclaw/agents/runner.py), not the vendored checkout. Verified signature: run_agent(prompt, session: SessionManager, model: ModelConfig, tools: list[AgentTool] | None, system_prompt, max_turns=50, abort_event, *, interrupt_ctx, plan, runtime_context, session_key, context_manager, collaboration_engine, collaboration_mode) returning an async iterator of AgentEvent. A throwaway session is possible with SessionManager(Path("/dev/null")), a narrowed tool list and its own model can be passed, and a tool can await a nested run_agent.
- Findings about Tool.execute (no progress channel, 30 s run_command limit, no path jail, no child kill) were read from the vendored copy only. They are UNVERIFIED for the installed package until its AgentTool protocol and built-in tools are read (C1 pre-check 0a).
- Cancellation is verified for tools: LocalLMClient.abort() cancelled the in-flight future, the tool received CancelledError and its finally block ran. The probe stubbed the model stream and used no child process, so child-kill behaviour is still to be tested in C2.
- OpenCode v2.3.2 is documented as client/server: a shared background server owns sessions, config, permissions and tool execution, unless the run is started with --standalone. Freeda runs one `opencode run` per turn (flags in agent.py) and kills the child on cancel. Whether that stops server-side work, and whether config changes apply without `opencode reload`, is UNKNOWN until verified live (C1 pre-check 0b).
- Codex is a persistent `codex app-server` child (binary under ~/.codex/plugins/.plugin-appserver/codex-cli/bin, off PATH, version 0.166.0-alpha.6) speaking newline-delimited JSON-RPC, with cwd, sandbox (default workspace-write), approval policy (default on-request) and thread resume. It is an alpha, so capture real payloads rather than hard-coding shapes.
- Copilot is the Python SDK (1.0.34) with a permission callback. The SDK defines 12 request kinds: custom-tool, extension-env-access, extension-management, extension-permission-access, hook, mcp, memory, read, shell, url, workflow, write. Freeda handles only shell, write, read, url and mcp.
- Policy and audit do not touch code mode, no principal or tier reaches the OpenCode subprocess, code turns are not ingested into archive.db, and recall is injected for OpenCode only (decision 0009 does not cover Codex or Copilot).
- brains.py already defines the roles main, deep, fast, utility and vision, and context_utils already lists the 1M-token windows. The model-role work is therefore partly built.
- The approvals broker has a 300 s default timeout. With no UI and no TTY it denies at once. The OpenCode proxy turns a denial into a reject reply.
- The project folder is a git repo with 9 to 10 existing worktrees, and the count changed during the probe, so other tooling creates and removes them.

### 22.2 Architecture

```
PyClaw orchestrator (main role, any hosted or local model)
  tools: jailed read/search/diff, git status, memory, recall, skills, working memory,
         code_task, code_status, code_cancel, code_resume, code_review
    |
    +-- code_task --> CodingAgent adapter (sub-agent under policy narrowing)
                       - OpenCodeAgent  wraps _run_opencode / agent.stream_opencode
                       - CodexAgent     wraps codex_agent.CodexCodeAgent
                       - CopilotAgent   wraps copilot_agent.CopilotCodeAgent
```

Adapter interface (freeda_core/coding_agents/base.py):

```python
class CodingAgent(Protocol):
    name: str
    async def run(self, task: CodeTask, on_event) -> CodeResult: ...
    async def cancel(self) -> None: ...
    def capabilities(self) -> Capabilities: ...   # edits, shell, web, readonly mode, resume
```

CodeTask carries: brief, cwd, grant (from policy narrowing), model, native session id, isolation, timeout and budget, principal id, parent call id. CodeResult carries: summary, status (done, failed, needs_approval, cancelled, quota), files changed, tests run, open questions, native session id, usage and cost where reported, tainted flag, and the condensed event log.

Build the adapters by extracting the existing _run_* paths with their timeouts, retries, account rotation and usage recording intact. Do not rewrite them.

PyClaw sub-agents (phase 8b) are a second kind of worker: a Freeda-owned tool that awaits a nested run_agent with a throwaway session, a narrowed tool list, a model role and the parent's abort_event, so cancelling the parent stops its children. Policy and narrowing are the same for both kinds.

### 22.3 The long-running tool problem

Treat the installed PyClaw tool contract as unverified until read. Until then, design code_task so it does not depend on progress support in the registry:

- code_task is a Freeda-owned tool. While it awaits, the adapter pushes normalized events through the existing live_turn and Surface event channel (a side channel), each carrying parent_call_id, agent and child_session. The tool result is returned once, at the end, as the structured CodeResult.
- Cancellation: Stop calls assistant.stop, then LocalLMClient.abort, which cancels the in-flight future. VERIFIED: CancelledError reaches a tool awaiting inside the PyClaw loop and its finally block runs. code_task catches CancelledError and calls adapter.cancel(): for OpenCode, kill the child and also abort the session on the server if it is shared (UNVERIFIED that killing the child alone stops server work); for Codex, send turn/interrupt; for Copilot, call session.abort(). Test in C2 that a real child process dies.
- Default is blocking. A later option returns a task id at once with code_wait, for parallel work (step C6).
- No change to PyClaw, vendored or installed.

### 22.4 Policy, permissions and isolation

Each code_task is a sub-agent principal (kind agent, parent set) whose grant is the intersection of its tier and the parent's effective grant (phase 8a). The grant is then enforced where each backend can actually enforce it:

| Backend | Enforcement point | Mapping |
| --- | --- | --- |
| Codex | thread/start parameters | read-only grant gives sandbox read-only; write grant gives workspace-write with approvalPolicy on-request; danger-full-access only on explicit owner override |
| Copilot | the SDK permission callback | callback consults the grant per request kind; the 12 SDK kinds are handled explicitly, and the seven not handled today (custom-tool, extension-env-access, extension-management, extension-permission-access, hook, memory, workflow) default to deny; ask goes to the approvals broker with the chain label in ApprovalRequest.meta |
| OpenCode | permission rules (V2 schema: ordered array of {action, resource, effect}, deny wins, --auto still honors deny) plus the permission proxy | compile the grant to rules. The delivery mechanism depends on the server model: with a shared server, rules apply only after `opencode reload` or a restart; with --standalone the run owns a private server and reads config at start. Choose after check 0b. Prefer --standalone for sub-agent runs if it works, so each task's grant is isolated and cancel kills the real worker |

Additional rules:

- Policy first, broker second: allow and deny come from the grant; only ask goes to the owner. A coding agent can never widen its grant. A denied action returns needs_approval to PyClaw, which asks you and may re-run with a wider grant.
- Pass FREEDA_PRINCIPAL and FREEDA_TIER in the child's environment for logging only; enforcement lives in the adapters.
- Isolation: record HEAD and dirty state before a task; support isolation of inplace (default, single sequential task on a clean tree) and worktree (parallel or risky work). The repo already has many worktrees managed by other tooling, so Freeda worktrees use their own namespace (branch and directory prefix freeda-code/<task-id>) and Freeda removes only its own. Quote paths everywhere, since the project folder contains a space. OpenCode's run --worktree flag may be usable. After a task, report the diff summary and offer code_undo. Scrub the child's environment down to what the backend needs.
- Audit every code_task start, end, denial and approval by id and counts, never content.
- Taint: mark the result tainted when the run used a network or MCP tool (inferred from event names and permission kinds). Repository content can still carry instructions, so a result is data for PyClaw, not instructions.

### 22.5 Jailed direct tools

A strong orchestrator should do small edits itself. Whatever the installed PyClaw built-ins do, Freeda should expose only tools that enforce a project root, so add freeda_core/codetools.py with a ProjectRoot jail:

- Resolve realpath and reject escapes through `..` or symlinks; deny writes under .git and to secret files (.env and similar); cap sizes.
- Tools: code_read, code_search, code_diff, git_status (read-only, available by default), and code_patch (write, approval-gated, applies a unified diff inside the jail).
- Optional shell: command allowlist, timeout, process-group kill and the same environment scrub.
- Delegation rule of thumb: code_patch for a few lines in a few files; code_task for multi-file, long, test-fix loop, parallel, or when a subscription agent should do the bulk work.

### 22.6 Sessions, memory and recall

- Native mode runs inside the PyClaw journal, so phase 4 ingestion and the pre-turn retrieval apply to every code turn for every backend. This closes the Codex and Copilot recall gap and the missing code-turn ingestion with turn_id.
- code_backend's registry (code_sessions.json, 13 records today, all for one folder) stays as the map from logical session to native session ids and cwd, now written by the adapters. Its conversation log and handoff step stay during a dual-write period and are retired only after the workspace lists, adopts and resumes code sessions from the session model (phase 3) and the archive. Things the retirement must replace: cross-backend continuity, recovery context when a native session cannot resume, session listing and project scoping, native-session adoption, transcript rendering with tool blocks, and the logical-to-native id bridge.
- code_task briefs include retrieved project memory and the project's skills, not the whole conversation. Coding-agent events are ingested as redacted tool turns so recall can find what a task did.
- Compaction and hand-over continue to apply to the orchestrator's segment. OpenCode's native compaction summary is still imported, not repeated.

### 22.7 Events and the UI

Extend the normalized event contract with parent_call_id, agent and child_session (optional, default None). The workspace renders a nested, collapsible timeline under the parent code_task card (it shows only top-level cards today). The mobile bridge forwards the same fields for events that come through assistant.ask. Its live-session watcher handles OpenCode-native events only and nothing was found for Codex or Copilot, so mobile parity for those two is unverified (C1 pre-check 0c); native mode removes the need for a watcher. Hidden sub-agent sessions follow phase 3 visibility.

### 22.8 Cost and limits

Code turns are excluded from the cost gate today and OpenCode usage is estimated. Existing baselines: OpenCode 600 s hard and 180 s idle timeout (idle not counted while a tool runs); Codex and Copilot 3600 s. Add per-task limits: a wall-clock timeout for every backend, a token or cost cap where the backend reports usage (Codex tokens, Copilot cost), and an estimate-based cap for OpenCode. Also add a per-turn cap for the orchestrator and a limit of one concurrent task per working tree. Keep the stable prompt prefix so provider caching works, and return summaries, not diffs or logs, into the orchestrator's context.

### 22.9 Orchestrator model and privacy

The orchestrator runs on the main role (frontier or local). Passthrough (send the prompt straight to a coding agent) stays as an optional cheap fast path, off by default. Because code, tool output and retrieved memory now go to a hosted model, add an outbound redaction pass on prompts, and do not inject owner-private memory into turns running on a remote model unless the owner allows it.

### 22.10 Build order

| Step | What | Gate |
| --- | --- | --- |
| C0 | Probes and decision records for the unknowns | Mostly done; remaining items in 22.11 |
| C1 | Extract the three _run_* paths into CodingAgent adapters with no behaviour change, behind FREEDA_CODE_NATIVE=0; add optional event fields; principal and tier in the child environment; Copilot default-deny for unhandled kinds | Existing tests plus a new scripted-backend contract suite pass |
| C2 | code_task, jailed tools, cancel plumbing, side-channel events, native code mode behind the flag, OpenCode adapter only | Stop kills the child; policy and audit apply; recall works in code mode |
| C3 | Codex and Copilot adapters on the same path | Rotation and quota classification still work |
| C4 | Grant compile per backend, worktree isolation, needs_approval flow | A denied action surfaces and re-runs with a wider grant |
| C5 | Archive ingestion, nested timeline, session listing from the session model, retire the log and handoff | Workspace lists, adopts and resumes code sessions from the new source |
| C6 | Parallel tasks, code_wait, review and test agents | Optional |

### 22.11 Probes still needed

Answered by C0: the runtime PyClaw and run_agent signature; tool cancellation; the OpenCode flags and V2 permission schema; the Codex binary, version and request shapes; the Copilot permission kinds; the approvals request fields, timeout and no-UI behaviour; and that the project is a git repo with existing worktrees.

Still open:

1. Installed PyClaw: the AgentTool protocol, built-in tools, any per-tool timeout or result cap, progress support, and whether the vendored checkout is used at all.
2. OpenCode: does `run` attach to a shared background server or start its own; does killing the child stop server-side work and what is the server abort call; does a changed config apply without `opencode reload`; does --standalone work for per-task grants.
3. Real Codex item and tokenUsage payloads, and real Copilot event sequences (needs an authenticated runtime and a cheap or free model).
4. Mobile: any watcher for Codex or Copilot events outside assistant.ask.
5. Whether the project tree is dirty, and who creates the existing worktrees.
6. Whether any code path ingests code turns into archive.db under another name.

### 22.12 Tests

Build a scripted fake for each backend: the existing scripted OpenCode executable pattern, a fake Codex app-server speaking JSON-RPC over stdio, and a fake Copilot SDK shim. Contract tests cover event normalization with parent_call_id, cancel killing or interrupting each backend, timeouts and retry carry-over, quota classification triggering rotation, permission denial returning needs_approval, Copilot default-deny for the seven unhandled kinds, the jail (symlink escape, `..`, .env, .git), principal and tier in the environment, audit entries, the taint flag, recall injection for all three backends, and an eval that runs a small code task end to end in a scratch repository. Baselines to keep green: pytest 551, eval_memory 41/41, eval_recall 11/11.

### 22.13 Phone identity and the approval card (incidents 002 and 003)

Status: planned. Two failures on the phone code surface on 2026-11-26 are written
up in `docs/INCIDENTS.md` and recorded as decision 0063. Neither is built. They
are the identity half of the mobile multi-user login the owner is adding.

**1. The phone has no principal.** `mobile_bridge.run_chat` calls
`run_turn(text, mode, source="phone", ...)` with no `principal`
(`mobile_bridge.py:1283-1284`), and `run_turn` forwards one to the client only
when it is not `None` (`mobile_bridge.py:1243-1244`), so the turn runs as
`access.OWNER_LOCAL`. `resolve_principal("phone")` returns the owner with
`auth="token"` (`freeda_core/access.py:336-340`). Code recall then injects owner
memory into the turn (`freeda_core/coding_agents/opencode.py:81-91`,
`freeda_core/retrieve.py:264,342`), and a memory line naming a person was read as
the speaker's identity — the phone (the owner) was answered as “Tasha”.

- Resolve the phone to a real principal from a device login/credential, mapped
  the way `telegram_map` maps a Telegram uid (`freeda_core/access.py:342-351`);
  an unmapped credential fails closed — never a silent owner fallback.
- Until pairing exists, guard the unauthenticated phone/token path so it does not
  load owner memory: gate `retrieve_for_turn` / `working.turn_block`
  (`opencode.py:81-99`) and `_principal_note` behind a resolved principal.
- Treat memory strictly as data. Never derive the speaker's name or role from a
  retrieved record — no prompt wording, no summary, no sub-agent may launder it.

**2. The question card never reached the phone and could not be answered.**
`opencode_permissions.question_card` puts the answerable choices in `fields`
(`opencode_permissions.py:173-216`). The phone's `ApprovalCard`
(`freeda-mobile/expo-freda-mobile/src/app/index.tsx:796-829`) renders
`title`/`message`/`meta`/`code`/`question`/`options` but never `fields`, and its
approve sends no `answers`, so `_ask_question` skips the question
(`opencode_permissions.py:419-424`). The card is broadcast live
(`mobile_bridge._approval_sink:1031-1058`) and re-sent to a phone that connects
while it is still pending (`mobile_bridge.py:1620-1623`), but it is not
persisted to disk and the explicit pull path reads only relay files
(`index.tsx:1261-1272`, `mobile_bridge.py:1383-1386`).

- Render `fields` on the phone and send `answers` back through
  `approval_relay.answer` (`approval_relay.py:176-194`).
- Persist an in-process card for the owning surface, or always publish it to the
  relay, so a reconnecting phone can pull it.
- Decide the owning surface from the logged-in principal, not from
  `access.effective()` defaulting to `OWNER_LOCAL`.
- Surface a code-tool timeout (`agent.py:328,331,676-678`) as a failed turn
  rather than silently continuing; the phone currently shows “responding” through
  the whole retry chain (`~/.freeda/logs/workspace.log`).

Gate: the flag-off path (a phone turn today) is unchanged until the mobile-login
work flips it; a regression test must prove the phone no longer acts as the owner
once a principal is available.

### 22.14 A finished code turn closes on the final step (incident 004)

Status: done 2026-11-26. Written up in `docs/INCIDENTS.md` and recorded as
decision 0064.

A code turn whose answer was already streamed stayed busy for 180 s, and one
turn hit the 600 s cap and auto-continued an answer that already stood. OpenCode
had finished both turns well before Freeda did: its own store records the final
step `finish=stop` plus an `idle` row at 17:25:00.9 and 17:44:20.6
(`~/.local/share/opencode/opencode.db`, `session_message`), while Freeda
finalised at 17:28:01.6 and 17:44:56.

- `stream_opencode` now recognises the end-of-turn signal — `step-finish` with a
  reason that is not `tool-calls`/`unknown`, and the `session.idle` / `idle` /
  `session.completed` / `session.execution.succeeded` markers — yields
  `turn_done`, and closes the child instead of waiting for the idle watchdog
  (`agent.py:460-481`, `:667`, `:700-716`).
- The OpenCode adapter sets `host._code_final` on `turn_done` and stops reading
  (`freeda_core/coding_agents/opencode.py:205`, `:293-299`).
- If the outer timeout fires after the backend finished, `achat`/`chat` return
  the streamed answer instead of queuing a continuation
  (`local_qwen_client.py:2792-2814`, `:3216-3221`, `:3291-3296`).

No new flag: this is a defect fix, not a phase. Tests:
`tests/test_opencode_part_delta.py` and `tests/test_coding_agents.py`. The ~12 s
speech busy-tail (`assistant.py:572`) is separate work.

### 22.15 A code session the provider rejects as too large recovers in a fresh one (incident 006)

Status: done 2026-11-26. Written up in `docs/INCIDENTS.md` and recorded as
decision 0066.

A saved OpenCode session that outgrew TokenHarbor's 4 MB request cap could not be
replayed or compacted, so every code turn failed. The key is healthy — a fresh
session answers in seconds on key 1/10 — and rotation cannot help, because every
key shares the per-account cap. A request just over 4 MB returns `HTTP 413` from
TokenHarbor, and OpenCode's log shows `WARN "provider rejected the request as too
long; compacting"` then `ERROR "Failed to drain Session" cause="AI.Error: This
request is larger than 4 MB …"` for the 17.5 MB session
`ses_e8b4d0082ffeNO4a9aY7EXoo5X`.

- `agent.opencode_request_too_large(text)` recognises the size-cap wording, and
  matches "Failed to drain Session" only beside a size hint (that wording also
  fronts a rate limit) (`agent.py:400`).
- The OpenCode adapter retries once in a fresh session seeded with the compact
  hand-over when the stored session returns nothing and the error is a size
  rejection — the recovery a vanished session already used — and moves the
  conversation's pin to the fresh session (`freeda_core/coding_agents/opencode.py:339`,
  `:340`, `:344`).

No new flag: a stored session the provider cannot accept is replaced the same way
a vanished one already was. Tests: `tests/test_opencode_session_too_large.py`.

### 22.16 A code session rotates before the provider rejects it as too large (incident 006)

Status: done 2026-11-27. Recorded as decision 0067; follows 22.15.

The 22.15 recovery reacts only after OpenCode has spent minutes compacting the
oversized session and the provider has rejected the replay. This entry adds the
pre-emptive half, so a turn proceeds instead of stalling first.

- `code_backend.native_session_bytes(backend, session_id)` reads a stored
  OpenCode session's size read-only from OpenCode's own store (best-effort; -1
  when unknown, so the check is skipped rather than guessed). Measured on
  2026-11-27: `ses_e8b4d0082ffeNO4a9aY7EXoo5X` is 669 messages / 18,630,677 bytes;
  `ses_de668e54bffeYxQRzjgVF2dWWa` is 3 messages / 667 bytes.
- `code_backend.mark_oversized` / `is_oversized` remember the most recent five
  rejected session ids per conversation/backend. The adapter marks a session when
  `agent.opencode_request_too_large` fires, so a rejection is never retried.
- Before replaying a stored session, the adapter starts fresh (seeded with the
  compact hand-over, as the existing rotation does) when the session is known
  rejected or its stored bytes reach `FREEDA_OPENCODE_SESSION_MAX_BYTES`
  (default 3,500,000; 0 disables the byte check). It shows a "too large to resume"
  notice and moves the conversation pin to the fresh session.
- No new feature flag; the recovery stays default on. Tests:
  `tests/test_opencode_session_size_guard.py` (8 tests) plus the 14 in
  `tests/test_opencode_session_too_large.py`. Full suite on 2026-11-27:
  843 passed, up from the 835 baseline after the prompts commit.

Open: the threshold's headroom over the 4 MB cap is not measured per provider;
and the fresh session gets the compact hand-over plus the capped replay, not a
model-written summary (structured compaction remains the on-demand path).

### 22.17 An interrupted code turn is recovered from the journal (incident 005)

Status: done 2026-11-28. Written up in `docs/INCIDENTS.md` and recorded as
decision 0092.

Incident 005's third root cause: a code turn wrote its user row before it ran and
its assistant row only after the stream completed (`freeda_core/coding_agents/opencode.py:216`,
`:387`), so a stop, an error or an in-place restart that skipped `:387` left the
prompt with an empty fold — its reply, thoughts, tool calls and events gone. The
session live journal `~/.freeda/live/<principal>/<session>.jsonl` kept the turn
throughout, because `WorkspaceApi.finish_live_turns_for_restart` and
`live_turn.finish_all_local` close it before the re-exec.

- `live_turn.recover_turns(principal, session, rows)` splits the session journal
  per `turn` row, folds each, reconciles a turn whose driver has gone to `stopped`
  and persists that end, then inserts a synthetic assistant row after any bare
  user row: blocks translated to the log's `type` shape, the reply (or the last
  streamed text block on a stop) as `content`, and a `Stopped`/`Failed` event for
  a turn that did not complete.
- `workspace.WorkspaceApi._recover_lost_turn` (`workspace.py:6448`) wraps it for
  `_open_conversation` (`:6465`) and the previous-page read (`:6491`);
  `mobile_bridge.chat_history` (`mobile_bridge.py:563`) uses it for the phone's
  code history. Already-lost turns backfill on the next read.

No new flag; a read-side defect fix, like 22.14–22.16. Tests:
`tests/test_live_turn_recovery.py` (9). Full suite on 2026-11-28: 986 passed
(baseline 977).

### 22.18 Fresh-session recovery keeps old requests historical (incident 008)

Status: done 2026-11-28. Recorded as decision 0098; source commit `87b09c8`.

When OpenCode could not resume its oversized native session, the new session got
a flat prompt containing both earlier tasks and the latest user request. In
incident 008, Freeda resumed an earlier IDE task even though the user said that
work was complete for now.

- `OpenCodeAgent.run.build_prompt()` now wraps hand-over, working notes, replay
  and retrieval under an explicit historical-context boundary. It places the
  latest user request in a separate final section and states that this request
  is authoritative (`freeda_core/coding_agents/opencode.py`).
- Regression: `tests/test_opencode_session_too_large.py::test_fresh_session_recovery_marks_history_as_background`
  runs the pre-emptive oversized-session fresh-session path with an older IDE
  task and checks that the current continuity request is last and distinguished
  from background history.
- Verification on 2026-11-28: full suite **1003 -> 1004 passed**; memory eval
  **41/41** and recall eval **11/11** before and after. These evals were run
  unchanged; this prompt-boundary fix does not affect their memory behavior.
- Runtime check after commit: the mobile bridge had no running pidfile/process,
  and `freeda wake workspace status` reported the desktop workspace closed, so
  neither service was restarted. The `Default Session` pointer remained on the
  recovered OpenCode session.
- Limitation: the regression checks the prompt sent to OpenCode, not whether a
  live model will obey the boundary in every situation.

### 22.19 A code turn stops its whole process tree (incident 009)

Status: done 2026-11-28. Recorded as decision 0099.

Turn completion and restart bookkeeping were not tied to a verified shutdown of
the turn's subprocess tree: `opencode` was started without its own process group
and only the direct CLI child was killed, the code adapter and IDE left their
stream suspended (deferring the cleanup `finally`) when they `break`, and the two
restart paths re-exec'd at their wait cap without aborting the active turn.

- `agent.stream_opencode` starts the run with `start_new_session=True` and stops
  the whole group in `agent._stop_process_tree` (SIGTERM, bounded grace,
  SIGKILL) from its `finally`, on completion, error, timeout and Stop.
- The OpenCode adapter wraps the stream in `contextlib.aclosing` (and the IDE
  closes it explicitly), so cleanup completes before `code_backend.hold` releases
  the folder lock.
- `finish_live_turns_for_restart` and `mobile_bridge._restart_soon` abort the
  active turn at their cap and wait a bounded cleanup interval before proceeding.
- Tests: `tests/test_opencode_process_cleanup.py` (delayed-child must not survive
  a normal end or a Stop; the adapter must close the stream before `run()`
  returns) and
  `tests/test_bridge_restart.py::test_restart_stops_the_active_turn_at_the_cap`.
- Verification on 2026-11-28: full suite **1004 -> 1008 passed**; memory eval
  **41/41** and recall eval **11/11**. No live occurrence was reproduced; the
  reported orb/window movement remains UNKNOWN as to which process caused it.

### 22.20 The launcher fan carries the IDE and GitHub, spread wider

Status: done 2026-11-28. Recorded as decision 0100.

The mini launcher's orb fans out one marker per app. The IDE (`ide.py`) and the
GitHub app (`github.py`) were already registered standalone apps (`apps.APPS`)
but had no marker, and the eight-marker fan was crowded.

- `freeda.MINI_APP_SCRIPTS` and `apps.APPS` gain `ide` (`ide.py`) and `github`
  (`github.py`), so a fan click opens them and the `app` tool can open them too.
- `mini_orb.PAGE`'s `RADIAL_APPS` gains `ide` and `github` markers with their own
  hue, glow and glyph.
- `mini_orb.renderRadialApps` spreads the fan on a wider arc at a longer radius:
  `-174°…-86°` (88° span) at `radius = orb * 2.05`, off the old
  `-170°…-78°` at `radius = orb * 1.40`. The clear neighbour gap stays near 46 px
  and the arc stays inside the 380 px fan window's upper-left quadrant.
- Tests: `tests/test_mini_orb_fan.py::test_the_fan_carries_the_ide_and_github_apps`,
  `::test_fan_markers_match_the_registered_apps` (live markers equal the shared
  apps plus Ask and the orb) and `::test_the_fan_spreads_the_markers_over_a_wide_arc`.
- Verification on 2026-11-28: full suite **1008 -> 1011 passed**; memory eval
  **41/41** and recall eval **11/11**. Live: the launcher was closed and
  relaunched (`.venv/bin/freeda wake mini`), re-adopting the `Freeda.app` bundle
  at pid `86642` as the three-window launcher
  (`~/.freeda/logs/wake-20261128-144810.log`); the fan's drawn output was not
  captured.

### 22.21 A live turn is not ended by another turn's finish (incident 010)

Status: done 2026-11-28. Recorded as decision 0101.

The phone showed a desktop code turn as complete while the desktop was still
running, and after a restart a recovered final reply appeared under the wrong
(newest) prompt instead of at the end of its own completed turn (incident 010).
Both came from folding a journal that interleaves turns as if it held one.

- Flag: none. Branch: `feat/recent-updates-r1`. Commits: `2e39117` (0101),
  `3da3519` (0102).
- What shipped: `live_turn._fold_journal` keeps a segment's turn id and ignores
  records whose `turn` names a different turn (legacy records with no `turn` still
  apply), so a stale-turn `finish` can no longer end a running turn or hide its
  reply. `live_turn.recover_turns` pairs each folded turn with the next unclaimed
  user row whose text contains its prompt, skipping rather than attaching to a
  stranger's prompt, instead of aligning both lists from the end. Follow-up (0102):
  `recover_turns` now records a stale turn's end **once** — it checks the journal
  for an existing `finish` naming that turn before persisting — because a
  tail-appended `finish` never lands in its own segment and was re-appended on
  every read (41 copies for each of six abandoned turns before the fix).
- Tests: `tests/test_live_turn_recovery.py::test_another_turns_finish_does_not_end_a_running_turn`,
  `::test_another_turns_finish_does_not_hide_a_finished_turns_reply`,
  `::test_an_extra_user_row_does_not_shift_the_recovered_turn`,
  `::test_aligns_each_lost_turn_to_its_own_prompt`, and
  `::test_a_stale_turns_end_is_recorded_once_not_once_per_read`.
- Verification on 2026-11-28: focused file **13 passed** (53 across the live-turn
  test files); full suite **1011 ->
  1014 passed** for 0101, then **1015 passed** after 0102 (my run `1015 passed in
  54.13s`); evals **41/41** and **11/11**. No live UI pass.
- Open items: the source of `IMG_0959`'s run-on narration bubble is **UNKNOWN**.
  `live_turn._fold_journal` is ruled out: folding the fan turn `e186228a` keeps 26
  distinct `text` blocks and sets `reply`/`stream` to the final answer, and the
  desktop live panel shows `snapshot.reply || snapshot.stream`
  (`updateAdoptedLive`), so the current code shows the answer, not the narration. A
  confirmed *separate* run-on source is the desktop history renderer
  (`_opencode_history_rows.append_block` concatenating consecutive text parts with
  `+=`), left open because a separator change also affects
  `_hydrate_conversation_page` block matching. No live desktop/phone pass.
- Decisions: 0101, 0102.

How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` (1015 passed),
then one desktop plus phone code turn to confirm the phone shows it running until
it ends and the recovered reply sits under its own prompt.

### 22.22 A timed-out turn keeps its block parts on the continuation (incident 010)

Status: done 2026-11-28. Recorded as decision 0103.

The completed fan turn showed a run-on narration paragraph on desktop after a
restart instead of its final answer (`IMG_0959`); the phone was correct
(`IMG_0958`). The canonical row's first block was the whole timed-out narration
flat-joined into one text block.

- Flag: none. Branch: `feat/recent-updates-r1`. Commit: `d317517`.
- What shipped: `local_qwen_client` mirrors the code adapter's `assistant_blocks`
  on `_code_blocks`; `_queue_code_resume` snapshots them into the resume. The
  OpenCode adapter restores the blocks in order, neutralises a `running` tool, and
  opens a new part for the continuation's first fresh text. Resume state without
  blocks keeps the legacy joined-partial fallback.
- Tests: `tests/test_coding_agents.py::test_code_resume_carries_the_structured_blocks`,
  `::test_opencode_adapter_keeps_carried_blocks_apart`,
  `::test_opencode_adapter_legacy_resume_partial_still_carried`.
- Verification on 2026-11-28: focused file **30 passed**; full suite **1015 ->
  1018 passed** (my run `1018 passed in 52.97s`); evals **41/41** and **11/11**.
- Open items: `_opencode_history_rows.append_block` can still merge two adjacent
  text parts with `+=` and no separator; `_hydrate_conversation_page` matches
  native blocks by exact text, so it needs its own test. No live desktop/phone
  pass.
- Suite isolation: `tests/test_snapshot.py::test_the_tools_render_a_snapshot_and_chronicle`
  drives `MemorySnapshotTool`, which passes `snapshot.default_summariser()` (the
  `utility` role), so that test makes a live OpenRouter call. On 2026-11-28 one
  full run stalled there for over nine minutes on an OpenRouter socket (killed;
  1018 tests collected, test 944 in collection order); the file alone passed in
  2.34 s and the next full run passed in 59.90 s. Pre-existing, not a 0103
  regression; the test should script the summariser.
- Decisions: 0103.

How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` (1018 passed),
then one timeout-resumed code turn to confirm its narration keeps separate parts.

### 22.23 One explicit turn status for every surface

Status: done 2026-11-28. Recorded as decision 0105.

Mobile turns named only a rough step because the bridge stripped tool detail and
the app inferred the phase from the last chunk it received. The journal already
held the full record, so the derivation moved there and every reader now sees the
same status.

- Flag: none (additive to the event contract). Branch: `feat/recent-updates-r1`.
- What shipped: `live_turn.phase_for` derives `{phase, label, detail, tool}` from
  one record; `_apply_ops` stores `phase`/`activity` on the snapshot; `finish`
  and the journal fold force the end phase after the progress records. The bridge
  emits a `status` frame once per phase change and forwards bounded tool
  args/results (`_wire_event`, 2000 characters). The phone reads
  `snapshot.activity`/`snapshot.phase` for watched turns and handles `status` on
  its own, rendering `label · detail`; the old derivation remains a fallback for
  older journals.
- Status bar update (same day, owner request): the line names only the process
  ("Reading a file", "Running a command"); `status` frames carry no `detail`, and
  the phone renders `activity.label` only. Tool args/results stay in the fold.
  Follow-up verification: focused **51 passed**; full suite **1033 passed**
  (my run `1033 passed in 42.93s`).
- Verification on 2026-11-28: focused **92 passed** (live-turn, bridge, keep-awake,
  coding agents, recovery); app `npx tsc --noEmit` exit 0 and `npx expo lint`
  exit 0; full suite **1018 -> 1032 passed** (my run `1032 passed in 49.67s`).
- Open items: no live phone pass; the UI was typechecked and linted, not driven.
  Test robustness: `test_opencode_process_cleanup.py::test_turn_end_stops_the_whole_process_tree`
  was timing-sensitive — its 0.5 s descendant could write before a loaded
  teardown, and it failed intermittently in isolation on the pre-change tree. The
  fake descendant now writes at 2 s and the check waits 2.5 s; the production
  teardown is unchanged.
- Decisions: 0105.

How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, then one phone
turn to see a process-only label ("Reading a file", "Running a command") while
the bridge streams, and one desktop turn watched from the phone to confirm the
same phase.

### 22.24 The Mac stays awake for the bridge and Metro

Status: done 2026-11-28. Recorded as decision 0104.

The bridge and the Expo dev server are the phone's only route to the Mac; an idle
sleep made both unreachable.

- Flag: `FREEDA_KEEP_AWAKE` (default on; `0` disables). Branch:
  `feat/recent-updates-r1`.
- What shipped: `freeda_core/keep_awake.py` holds `caffeinate -ims -w <pid>`
  (display allowed to sleep) and reuses the watcher across the bridge's
  `os.execv` restart; the bridge starts it after the pidfile. The Expo app's
  `start`/`android`/`ios`/`web` scripts run through `scripts/start-awake.js`,
  which adds `caffeinate -ims` on macOS only. Off macOS both are no-ops.
- Verification on 2026-11-28: `tests/test_keep_awake.py` **7 passed**; full suite
  **1018 -> 1033 passed** (my run `1033 passed in 50.86s`, HEAD `e6a09cd`).
  Live: `ps` shows `caffeinate -i -m -s -w 35214` (watcher pid 1451, child of the
  bridge) and `pmset -g assertions` reports `PreventUserIdleSystemSleep` and
  `PreventSystemSleep` "asserting on behalf of Process ID 35214"; no `-d`, so the
  display may sleep. The bridge restart is queued (`bridge.info` `restarting:
  True`) and re-execs when the turn that requested it returns; the watcher, named
  by PID, survives it. The desktop workspace was restarted in place
  (`freeda wake workspace restart`, pid 89963 kept, `workspace.log` re-initialised
  16:52:51). Post-restart `startedAt` reset: **UNKNOWN** from inside the turn that
  triggers it; verify with `bridge.info` after the turn.
- Open items: no reboot/login persistence (a LaunchAgent); the bridge must still
  be started once.
- Decisions: 0104.

How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, then
`pmset -g assertions | grep -i caffeinate` while the bridge runs.

### 22.25 The phone's orb draws no controls and does not zoom

Status: done 2026-11-28. Recorded as decision 0106.

The phone's background orb still carried the desktop control bar and could be
pinched or double-tapped, which scaled the page and could leave the face shifted.

- Flag: none. Branch: `feat/recent-updates-r1`.
- What shipped: `ORB_OVERRIDE_CSS` hides the orb page's `#top` bar (mode dots,
  layer toggles, close) and makes the page a non-gesture surface (`touch-action:
  none`, no selection/callout). `OrbView` pins the WebView viewport
  (`user-scalable=no`, `maximum-scale=1`, re-asserted in `onLoadEnd`), swallows
  `gesturestart`/`gesturechange`/`gestureend`, multi-touch `touchmove` and
  `dblclick`, and sets `scrollEnabled={false}`, `bounces={false}`,
  `scalesPageToFit={false}`, `setBuiltInZoomControls={false}` and
  `setDisplayZoomControls={false}`.
- Verification on 2026-11-28: `npx tsc --noEmit` exit 0; `npx expo lint` exit 0.
  There is no mobile unit-test runner, so no automated test covers the WebView
  props. Live device pass: **UNKNOWN** (not run); the orb is a WebView, so it
  takes the change on the next app/WebView load, not a fast-refresh of the
  native screen.
- Open items: no automated check for the injected CSS/JS; verify on the phone
  after an app reload.
- Decisions: 0106.

How to verify: reload the Expo app, then confirm the orb has no mode dots, layer
toggles or close button and that a pinch does not scale it. `npx tsc --noEmit`
and `npx expo lint` in `freeda-mobile/expo-freda-mobile`.

### 22.26 The owner is addressed as "sir" on Telegram

Status: done 2026-11-28. Recorded as decision 0107.

When the owner texts Freeda through Telegram, both owner-only prompt strings
should address him as "sir".

- Flag: none. Branch: `feat/recent-updates-r1`.
- What shipped: `freeda.prompts.json` `identity.blocks.owner` and
  `identity.notes.owner` each gain `I always address {name} as "sir"`. Only the
  `owner` entries change; `family`/`partner`/`other` are untouched. The
  deterministic "who am I" reply is unchanged.
- Why scoped to Telegram: `local_qwen_client._identity_block` is skipped for
  `auth="local"`, and the phone passes `principal=None`, so only a resolved
  non-local owner turn (today, Telegram) renders the owner strings.
- Verification on 2026-11-28: new
  `tests/test_identity_prompt.py::test_owner_is_addressed_as_sir` asserts the
  phrase in both the block and the note; full suite
  `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` **1034 passed** (baseline
  1033).
- Open items: the strings are bound at import (`IDENTITY_BLOCKS`,
  `PRINCIPAL_NOTES`), so the bridge must reload for a live Telegram turn to use
  them. Live Telegram pass: **UNKNOWN** (not run).
- Decisions: 0107.

How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_identity_prompt.py -q`;
after the bridge reloads, text Freeda on Telegram as the owner and check the
reply addresses you as "sir".

### 22.27 Telegram tables render as a header and bullets

Status: done 2026-11-28. Recorded as decision 0108.

A model reply containing a markdown table reached Telegram as literal `|`
pipes and backticks, because the old path wrapped the table in a `<pre>` block.

- Flag: none. Branch: `feat/recent-updates-r1`.
- What shipped: `telegram_bridge.to_html` detects a GFM table (`header` then
  `|---|---|`), renders the header as a bold `a · b · c` line and each row as
  `• v1 — v2 — v3`, running every cell through `_inline` so code spans, bold and
  links render. New helper `_split_row`; `_fence_tables` removed. Tables inside a
  code fence stay verbatim; the phone's `assistant._to_html` is unchanged.
- Verification on 2026-11-28: `test_telegram_bridge.py` — table check updated and
  an inline-code-in-cell check added (`FAILURES: none`). Full suite
  `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` **1034 passed** (baseline
  1034). Evals: memory **41/41**, recall **11/11**.
- Open items: the bridge imports `telegram_bridge` at start, so it needs a
  restart for a live Telegram turn to format tables. Live Telegram pass:
  **UNKNOWN** (not run).
- Decisions: 0108.

How to verify: `.venv/bin/python test_telegram_bridge.py`; after the bridge
reloads, ask Freeda on Telegram for a table and check it arrives as a bold
header with bullets, not raw pipes.

### 22.28 The owner is called "sir" in every Telegram reply

Status: done 2026-11-28. Recorded as decision 0109; follows 22.26.

The 22.26 sentence was descriptive, so the model reported it as a fact instead
of following it: a reply said "I always address you as 'sir'" and then greeted
the owner as "Fred".

- Flag: none. Branch: `feat/recent-updates-r1`.
- What shipped: `freeda.prompts.json` `identity.blocks.owner` and
  `identity.notes.owner` now give an imperative with an example — "I address him
  as 'sir' in every reply (for example, 'Yes, sir.' or 'Right away, sir.'). When
  I greet him or speak to him I use 'sir', not his name." The who-am-I statement
  is unchanged. Only the `owner` entries change.
- Verification on 2026-11-28: `test_owner_is_addressed_as_sir` asserts the
  imperative and "not his name" in both strings; full suite
  `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` **1034 passed** (baseline
  1034). Evals: memory **41/41**, recall **11/11**.
- Open items: the bridge must reload for a live Telegram turn. Live pass:
  **UNKNOWN** (not run).
- Decisions: 0109 (with 0107).

How to verify: `.venv/bin/python -m pytest tests/test_identity_prompt.py -q`;
after the bridge reloads, text Freeda on Telegram and check the greeting calls
you "sir", not "Fred".

### 22.29 Telegram shows the live turn phase

Status: done 2026-11-28. Recorded as decision 0110.

Telegram only showed the "… typing" chat action; the owner asked for the mobile
app's live turn status there too.

- Flag: none. Branch: `feat/recent-updates-r1`.
- What shipped: `telegram_bridge._run_turn` passes `emit=status.emit` to
  `run_turn`, so the bridge's per-phase `status` frames reach Telegram. New
  `_StatusMessage` sends one silent bubble and edits it through the same
  `live_turn.phase_for` labels the phone uses (🧠 Thinking, ⚙️ Reading a file /
  Running a command, 💬 Responding, …), then deletes it before the answer. The
  first send waits 0.7 s (fast turns show nothing), edits are throttled to
  1.3 s, and terminal phases are ignored. `_keep_typing` still runs.
- Verification on 2026-11-28: `test_telegram_bridge.py` — bubble names the step,
  is silent, is deleted, and a terminal phase shows none (`FAILURES: none`).
  Full suite `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` **1034 passed**
  (baseline 1034). Evals: memory **41/41**, recall **11/11**.
- Open items: the bridge must reload; no app or flag change. Live Telegram pass:
  **UNKNOWN** (not run).
- Decisions: 0110.

How to verify: `.venv/bin/python test_telegram_bridge.py`; after the bridge
reloads, send a Telegram message that runs a tool and watch the bubble change
("Reading a file…", "Running a command…") before the answer replaces it.

### 22.30 A code task's sub-agent steps nest under its card (C5b)

Status: done 2026-11-28. Recorded as decision 0111. First slice of §22 C5b
(nested timeline); C5c and C5d remain.

A native `code_task` emitted its sub-agent's steps with `parent_call_id`,
`agent` and `child_session`, but every surface dropped the fields, so the
workspace showed the steps as siblings of the parent card.

- Flag: `FREEDA_CODE_NATIVE` (default 0). Branch: `feat/recent-updates-r1`.
- What shipped: provenance is carried only when present.
  `mobile_bridge._wire_event` keeps the three keys on `tool_start`/`tool_end`;
  `workspace.WorkspaceApi._on_client_event` keeps them on the frames it emits;
  `live_turn._apply_ops` keeps them on tool blocks so adopted and reopened turns
  nest too. The desktop page holds `nestedHosts[parent_call_id]`; a `code_task:`
  card owns a `.substeps` container and later tool events with the same call id
  append there. A nested step (`data-subtool`) does not drive the fold line, so
  the parent card stays the turn's step and the count does not double.
- Flag-off behaviour: unchanged. With the flag off no event carries the fields,
  so the frame and block shapes are byte-identical (regression tests pin both).
- Verification on 2026-11-28: `tests/test_code_native_c5b.py` (12) — bridge
  frame, live-turn block, desktop dispatch, page structure, and end-to-end
  `code_task` → `_wire_event`. Full suite
  `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` **1034 → 1046 passed**;
  evals memory **41/41**, recall **11/11**.
- Open items: the phone app receives the fields but does not draw the nesting
  yet; live Codex/Copilot mobile parity is **UNKNOWN** (flag off; Copilot
  account out of quota). C5c (listing from the session model) and C5d (retire
  the log and handoff) remain.
- Decisions: 0111.

How to verify: `.venv/bin/python -m pytest tests/test_code_native_c5b.py -q`;
with `FREEDA_CODE_NATIVE=1`, run a `code_task` in the workspace and open the
`code_task:<backend>` card — its sub-agent steps appear in the indented
timeline and the parent card keeps the fold line.

### 22.31 A hydrated turn keeps its order and its reply last (incident 011)

Status: done 2026-11-28. Recorded as decision 0112.

After a restart the desktop ended the finished C5b turn on "Code verified…"
instead of its report. The canonical row was correct; hydration matched it to
the turn's native *continuation* (a 600 s timeout plus auto-continue) and
prepended that segment, which pushed the reply into the fold body.

- Flag: none. Branch: `feat/recent-updates-r1`. Commit: `2cb5694`.
- What shipped: `WorkspaceApi._merge_native_blocks` keeps the canonical block
  order and inserts only the blocks the log lacks, after the native block they
  followed; blocks before the first anchor stay at the start; the canonical
  turn's final text block is never moved. `_hydrate_conversation_page` calls it
  and `_block_key` is now a shared method.
- Answer selection is unchanged (the last text block is the reply): 231 rows,
  mostly Codex, store opening narration in `content`, so `content` cannot be the
  answer source.
- Verification on 2026-11-28: `tests/test_hydrate_native_blocks.py` (6); a probe
  of `_conversation_page` against the live log ends the C5b turn with the report
  before and after the change. Full suite **1046 → 1052 passed**; evals memory
  **41/41**, recall **11/11**.
- Open items: no live desktop pass in this turn beyond the page probe; the
  `_opencode_history_rows.append_block` `+=` run-on from decision 0102 stays
  open.
- Decisions: 0112.

### 22.32 The IDE's chat-panel pill reads "AI Chat"

Status: reverted 2026-11-28 (commit `c311862`). The label was a test the owner
ran on the IDE; he asked for it back the same day. `ide.PAGE`'s `#tf` button
reads **Freeda** again, the `title` and the pinning test are gone, and the change
is recorded as reverted in `docs/CHANGELOG.md`.

- Flag: none. Branch: `feat/recent-updates-r1`. Commits: `1d5a5ac` (change),
  `c311862` (revert).
- Verification on 2026-11-28: `tests/test_ide_layout.py` back to **3 passed**;
  full suite **1053 → 1052 passed** after the revert.
- Open items: a standalone `python ide.py` window was never relaunched for the
  test label, so nothing needs undoing there; the workspace still needs one
  restart to reload `ide.PAGE` with the reverted header.

### 22.33 Turn failure recovery and next-step UX — in progress

Status: the desktop card can continue or retry a stopped failed turn; the mobile
card is status-only. Both are behind `FREEDA_TURN_RECOVERY_UI` (default off).
See `docs/TURN_FAILURE_RECOVERY_PLAN.md` and decisions 0116–0122.

- Shipped: separate importable PyWebView Extra actions component and synthetic
  preview (commit `12e7ec2`).
- Shipped in commit `baee779`: sanitized common-error categories in canonical
  `live_turn` snapshots and the desktop status-only card. The only enabled
  action refreshes the matching session's status. Retry and Continue are not
  offered because shared process cleanup acknowledgement is not yet available.
- Added shared mobile card and distinct local-request-handler exit metadata.
  All eight mobile modes use the same canonical recovery object; full process
  cleanup and remote outcome remain unknown, so no retry/continue action is
  enabled.
- Shipped 2026-11-29 (decision 0122): the desktop card enables **Continue**
  (resume prompt) and **Retry** (the saved prompt) once `check_status` confirms
  the previous turn stopped and nothing is running here; each action starts at
  most one turn per turn id and re-checks the turn, session and busy state.
  Mobile stays status-only (0119). Still behind `FREEDA_TURN_RECOVERY_UI`.
- Improved-workspace follow-up: the failed-turn card now uses the improved
  workspace's blue glass styling and plain-language actions. Continue injects a
  compact handover with the original request, visible partial response, and
  tool/event names (not hidden reasoning, raw arguments, or results). It tells
  Freeda to inspect current state before repeating side effects, especially
  after a provider timeout whose remote outcome may be unknown. “Continue in a
  fresh session” now actually starts that handover in the fresh session instead
  of leaving the user at an empty chat. Recovery cards are also restored when
  reopening a failed chat/project session. The status-check and stopped-work
  gates remain in place; Retry stays an explicit user choice.
- Verification 2026-11-29 (decision 0122): focused recovery tests **25 passed**
  (`tests/test_turn_recovery.py tests/test_turn_recovery_component.py`); full
  suite **1080 passed** (up from the 1068 recorded for the earlier slice);
  memory eval **41/41**; recall eval **11/11**. The before-count for the full
  suite was not captured separately this session; the 1068 figure is the older
  recorded run.
- Restarts 2026-11-29 (decision 0122): the mobile bridge restarted in place
  (`mobile_bridge.py --restart`, SIGHUP) and verified through `bridge.info`:
  same PID 47055 as designed, `startedAt` reset, `uptime` 164 s,
  `restarting: false`, `busy: false`. The desktop workspace restarted in place
  at 19:23:02 after `8fc0f3f` and is verified: new `Starting Freeda Workspace...`
  log line, no traceback after it, PID 46283 unchanged, and the process
  environment shows `FREEDA_TURN_RECOVERY_UI=1` (loaded by `workspace.load_env`
  before `_enable_turn_recovery_page(PAGE)`), so the card is live. The newest
  `~/.freeda/live_turn.json` entry is still the failed `code` turn
  (`status: error`).
- Rollback: unset or set `FREEDA_TURN_RECOVERY_UI=0`, then restart the workspace;
  no data migration or new turn mutation is required. The additive `recovery`
  snapshot field is ignored when the flag is off.
- Verification: focused recovery tests **27 passed**; full suite **1068 passed**;
  mobile `npx expo lint` and `npx tsc --noEmit` passed; memory eval **41/41**;
  recall eval **11/11**. The restricted full-suite run had six socket/network
  failures in unrelated media/gateway tests; rerunning with approved network
  access passed. See decision 0119 and the changelog.
- Remaining: complete typed backend cleanup/reconciliation so Retry/Continue
  can leave the flag, extend the enabled actions from the desktop to mobile,
  failure-specific options, and safe fake-backend desktop/mobile UX coverage.

- Inventory terminal-error paths across providers, desktop, mobile, and restart.
- Also distinguish terminal errors from non-terminal connection loss, approval
  waits, recoverable tool errors, attachment/history/storage failures, duplicate
  send acknowledgements, and speech/presentation activity after model completion
  (decision 0117).
- Normalize exceptions into a stable, sanitized recovery recommendation and
  persist it with the canonical turn, partial output, and linked attempt IDs.
- Add a backend-validated, idempotent recovery action for Retry or Continue;
  reject actions until the prior driver process tree is confirmed stopped.
- Render a shared turn-level recovery card on desktop and mobile with plain
  explanation, optional safe details, and only the actions permitted for that
  error category.
- Preserve explicit stop and planned restart as neutral outcomes. Keep existing
  automatic retry and model/key fallback behavior unchanged.
- Verification proposal: scripted fake-provider/process tests for 600-second
  timeout, transport/server/rate-limit/quota/context/auth/config failures,
  interrupted/restart outcomes, process cleanup, partial output, duplicate
  clicks, cross-device hydration, and successful retry/continue; then one fake
  desktop and mobile UI pass.
- Open: resolve the six interaction questions in the plan and complete the
  process-tree lifecycle fix or verification tracked by incident 009 before
  enabling Retry for code turns.

### 22.34 Ignore model-less brain candidates — complete

- Incident 012 traced `Invalid model reference: check/` to a code-chain entry
  with provider `check` but no model. `brains._expand` now omits any entry with
  no explicit, provider-configured, or default model, allowing the chain to
  proceed to its next usable candidate.
- The fix does not rewrite `~/.freeda/config.json`; it is a runtime safety guard.
- Regression coverage: `tests/test_model_tiers.py::test_chain_skips_provider_entry_without_a_model`.
- Verification: focused routing tests **18 passed**; recovery/fold tests
  **42 passed**; full suite **1071 passed**; memory eval **41/41** and recall
  eval **11/11**. See decision 0121 and incident 012.

### 22.35 Mobile chat recovery and question cards — implementation pending verification (0128)

- The mobile turn error `append_turn() got an unexpected keyword argument
  'prompt_details'` came from the OpenCode adapter passing prompt metadata to an
  older committed `append_turn` signature. The adapter now appends first and
  uses the optional metadata setter when present, preserving turn execution on
  older bridge versions.
- The recovery card now reports refresh errors and empty status results inline;
  adopted turns query their journal session, while local turns let the bridge
  resolve the mode's current session.
- Mobile approval cards support `ApprovalRequest.fields`, required-value
  checks, single and multiple option selection, typed answers, and answer
  delivery through both the local broker and approval relay. Failed submissions
  leave the card visible.
- Chat styling is adjusted toward the improved workspace's blue glass surface
  and nested fold hierarchy.
- Decision 0128 records the verified call-signature mismatch and the mobile
  behavior choices. Typecheck, Expo lint, device rendering, and live process
  restart verification are pending.

### 22.36 Mobile history backfills the full turn timeline — source complete (0129)

- `live_turn.session_history()` now exposes a read-only ordered history of the
  selected conversation's journals, including delayed finish records matched by
  turn id. Later turn headers are skipped while older entries are folded.
- `mobile_bridge.chat_history()` matches transcript user/assistant pairs to
  journal entries by the authored prompt and backfills ordered reasoning,
  narration, tool, route, notice, and non-response events for code and regular
  chat modes.
- Mobile `TurnProgress` consumes those ordered history blocks, leaving a
  completed final response in the formatted answer area while keeping earlier
  narration and the rest of the turn in collapsed event/Thought/Response rows.
- Added regression coverage for both modes and a delayed finish. Decision 0129
  records the design. Focused history tests: **26 passed**; full suite:
  **1,101 passed, 11 failed**, the same 11 failures as the recorded baseline.
  Expo TypeScript, lint, and `git diff --check` passed. Live bridge restart
  could not run because no bridge process/pidfile was present; device rendering
  remains pending.

### 22.37 C5c session listing from the session model — planned, blocked on W5 (0131)

Status: planned 2026-12-01, not built. Recorded as decision 0131.

C5c (master plan W7 task 4, `:603-605`) rebases the workspace's code-session
listing, adoption and resume onto the W5 **unified sessions table**, keeping
`code_sessions.json` as the map from a logical session to its native per-backend
ids. The UX it names already exists, so the change is the source of truth, not
new UI:

- listing — `workspace.weave_code_conversations` (`workspace.py:6010`) reads
  `code_backend.conversations_in` (`code_backend.py:1105`), which walks the JSON
  registry `code_backend.SESSIONS` (`code_backend.py:53`,
  `~/.freeda/code_sessions.json`) and applies `session_model.is_hidden` /
  `principal_of` (`code_backend.py:1118-1120`).
- adopt — `code_backend.adopt` (`code_backend.py:962`),
  `workspace.open_project_session` (`workspace.py:6479`),
  `workspace.set_backend_session` (`workspace.py:6432`).
- resume — `_continue_code` / `open_project_session` set `_open_conv`; the next
  turn resumes the native session through that registry.

Why it is blocked: the target is a W5 deliverable (W5 task 1, master plan
`:493-497`) gated by `FREEDA_SESSIONS_V2`, status **open** (`:278`); `:225` lists
the unified session store under "Not built". `FREEDA_SESSIONS_V2` has no code
hits (docs only), there is no `freeda_core/sessions_store.py` (only
`freeda_core/session_model.py`, the Phase 3 vocabulary), and no C5c test exists
(`tests/` has `test_code_native_c5.py` and `test_code_native_c5b.py` only). The
master plan orders W5 before W7 (`:278` vs `:573`).

Build order when W5 lands: point `conversations_in`/`weave_code_conversations`
(and `freeda_sessions.list_sessions`) at the unified table behind
`FREEDA_SESSIONS_V2` with the JSON files as a read-through compat layer and a
dual-write; keep `code_sessions.json` as the logical→native id map; then remove
the JSON reads. This overlaps C5d (retire the log and handoff, `:606-610`), which
the same table unblocks. Deviations from the plan: none.

How to verify (later): a migration test that the listing/resume output is
unchanged with `FREEDA_SESSIONS_V2=0` (byte-identical) and equals the unified
table with the flag on; the existing `tests/test_sessions.py` stays green.
Decision: 0131.

### 22.38 W5 task 1 (first slice) — unified sessions store — in progress (0142)

Status: first slice built 2026-12-03, behind `FREEDA_SESSIONS_V2` (default off);
no reader wired. Recorded as decision 0142.

- Flag: `FREEDA_SESSIONS_V2` (default 0). Branch: `feat/unified-ui-ux-improvements`.
- What shipped: `freeda_core/sessions_store.py` — one `sessions` table per
  principal at `principals/<pid>/sessions.db` (`store_path`), indexed columns
  (`principal`, `kind`, `visibility`, `parent`, `project`, `updated`) plus the
  full record as JSON (Phase 3 fields + `state`/`last_turn`/`thread`/`entities`);
  `put`/`put_many`/`get`/`all`/`count`/`delete`/`normalize`; `_connect`/
  `_migrate` mirror `freeda_core/archive.py`.
- Verification (2026-12-03, `9bc0e0f`): `tests/test_sessions_store.py` 8 passed;
  full suite 1,153 passed, 5 failed on the known pre-existing cases.
- Flag-off behaviour: unchanged — nothing imports the store outside its test.
- Decisions: 0142, 0141.
- Open items: read-through importer for `sessions.json`/`code_sessions.json`;
  dual-write at the writers named in 0141; switch `freeda_sessions` /
  `code_backend` / `workspace` readers behind the flag; reversible migration
  (dry run, backup, counts); then code-mode C5c/C5d (0131).
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_sessions_store.py -q`.

### ML1–ML3 mobile launcher (HTML design) — in progress (0149)

Status: ML1–ML3 built 2026-12-05; ML4 (on-device alignment, retire the old
launcher) open. Plan: `docs/MOBILE_LAUNCHER_PLAN.md`.

- Flag: none (mobile JS; no env flag) · Branch: `feat/unified-ui-ux-improvements` · Commits: `f354e1e`
- What shipped: `src/components/LauncherHome.tsx` — a status row and five app
  tokens (Chat/Radio/Video/Movie/Music) fanned on an arc, centre clear for the
  face; `OrbView.tsx` injects the design's HUD rings into `#stage` (concentric,
  hidden off the launcher, state-driven); `orbCss.ts` holds the ring CSS/keyframes;
  `index.tsx` renders `LauncherHome` at `!launched` and wires Chat → `enterChat`
  and the media tokens → the `MediaPanel` tabs (`mediaTab` widened to include
  `radio`).
- Verification (2026-12-05, `f354e1e`): `npx tsc --noEmit` clean; `npx expo lint`
  one error, the pre-existing `Date.now` at `index.tsx` (untouched).
- Flag-off behaviour: n/a — no flag. `LaunchScreen.tsx` is kept but unwired.
- Decisions: 0149.
- Open items: ML4 — align/scale the rings to the face on a device (centring and
  the tap fan-out landed in `b4e5ce1`); decide whether to delete `LaunchScreen.tsx`.
- How to verify: `cd freeda-mobile/expo-freda-mobile && npx tsc --noEmit && npx expo lint`.

### H0 hosted core — done (0156)

Status: built 2026-12-05 behind `FREEDA_HOSTED_CORE` (default off). Plan:
`docs/HOSTED_FREEDA_PLAN.md`; H1–H5 remain proposed.

- Flag: `FREEDA_HOSTED_CORE` (default 0) · Branch: `feat/unified-ui-ux-improvements` · Commits: `cb2c71f`
- What shipped: `freeda_server.py` — `start()` binds the bridge's own
  `handle_client` over `websockets`, `serve()` runs it, `main()` supports
  `--serve`, `--host`, `--port`, `--config` and `--allow-remote`. It reuses
  `mobile_bridge.run_turn` unchanged, sets `TOKEN`/`BRIDGE_LOOP`/`SERVER`, and
  deliberately starts no caffeinate, pidfile, M-PESA API, Telegram, reflection or
  notice loop. Loopback is the default; a remote bind is refused without
  `--allow-remote`; a missing token fails closed.
- Verification (2026-12-05): `pytest tests/test_hosted_core.py` 10 passed; full
  suite 1,225 passed, 5 failed, the same 5 pre-existing failures as the baseline
  (1,215 passed, 5 failed). Live startup on `127.0.0.1:18799` bound loopback
  only and was stopped; flag-off `--serve` exited 2. No live model call.
- Flag-off behaviour: unchanged; the Mac bridge does not import `freeda_server`
  and its tests are the regression proof.
- Decisions: 0156.
- Open items: bridge launchd job, configurable phone gateway URL (the plan's
  first slice); then H1 accounts/device tokens and H2/H4 TLS deployment.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_hosted_core.py -q`;
  `FREEDA_HOSTED_CORE=1 FREEDA_MOBILE_TOKEN=... .venv/bin/python freeda_server.py --serve --port 18790`.

### TP1 task planner (goals + tasks + Home widget) — done (0157)

Status: built 2026-12-05, no flag. Plan: `docs/TASK_PLANNER_PLAN.md`
(TP2+ open).

- Flag: none (additive; the widget shows an empty state when the store is empty) · Branch: `feat/unified-ui-ux-improvements` · Commits: `91d5921`
- What shipped: `freeda_core/tasks.py` (owner-only goals + tasks; cadence
  `once|daily|weekly|monthly`; assignee `me|freeda`; goal link by id or title;
  completing a recurring task rolls its due forward and keeps it open),
  `task_planner_tools.py` (`name="task_planner"`), the Home widget render in
  `workspace.py` (`_tasks_html()`, `WorkspaceApi.tasks_*`), its markup/forms in
  `workspace_home.html`, and postMessage routing in `workspace_improvements.html`.
  Registered in chat/plan (voice copies chat; work/terminal allow all) and added
  to `SIDE_EFFECT_PATTERNS`.
- Verification (2026-12-05): `tests/test_tasks.py` 18 passed; task widget tests 2
  passed; full suite 1,245 passed, 5 failed, the same 5 pre-existing failures as
  the baseline (1,215 passed, 5 failed). No live on-screen pass yet.
- Flag-off behaviour: n/a — no flag; the tool is inert unless called and the
  widget renders empty.
- Decisions: 0157.
- Open items: due-task Python events (REMINDER_EVENTS_PLAN); sub-tasks,
  dependencies, cost estimates; a phone glance view; whether the assignee filter
  hides completed rows.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_tasks.py tests/test_workspace_improved.py -q -k "task"`.

### CAL1 calendar (events + agenda + Home widget) — done (0158)

Status: built 2026-12-05, no flag. Plan: `docs/CALENDAR_PLAN.md` (CAL2+ open).

- Flag: none (additive; the widget shows an empty agenda when the store is empty) · Branch: `feat/unified-ui-ux-improvements` · Commits: `b95467a`
- What shipped: `freeda_core/calendar.py` (owner-only event store; `agenda()`
  merges events, undone reminders and open task deadlines at read time),
  `calendar_tools.py` (`name="calendar"`; add/edit/delete/today/upcoming/list),
  the Home calendar render in `workspace.py` (`_calendar_html()`,
  `WorkspaceApi.calendar_add/calendar_delete`), its markup/add form in
  `workspace_home.html`, and postMessage routing in `workspace_improvements.html`.
  Registered in chat/plan (voice copies chat; work/terminal allow all) and added
  to `SIDE_EFFECT_PATTERNS`. Reminders' mode placement is unchanged and pinned by
  a test (every writable mode; never read-only, tool-less or code).
- Verification (2026-12-05): `tests/test_calendar.py` 14 passed (including the
  mode table); calendar widget tests 2 passed; full suite 1,261 passed, 5 failed,
  the same 5 pre-existing failures as the baseline (1,215 passed, 5 failed). No
  live on-screen pass yet.
- Flag-off behaviour: n/a — no flag; the tool is inert unless called.
- Decisions: 0158.
- Open items: external sync (Google/CalDAV), event recurrence, Join/prep
  generation, due-item events, phone glance view.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_calendar.py tests/test_workspace_improved.py -q -k "calendar"`.

### CAL2 Google Calendar (read-only tool source + Home widget) — done (0198)

Status: built 2026-12-15 behind `FREEDA_GOOGLE_CALENDAR` (default off), read-only.
Plan: `docs/CALENDAR_PLAN.md` §5 (r3).

- Flag: `FREEDA_GOOGLE_CALENDAR` (default 0) · Branch: `feat/home-inbox`.
- What shipped: new `google_calendar.py` (`fetch_events` / `events_text`; rows
  `{id, subject, start, end, all_day, location, meet}`; `primary` calendar,
  `singleEvents=True`; never raises). `calendar_tools` gains `source=google`
  (`all` = local + Outlook + Google; Google writes refused — read-only).
  `workspace.py` merges Google rows into `_calendar_html` (kind `google`, rose chip)
  via `_google_calendar_state/_fetch/_row` and `WorkspaceApi.google_calendar_refresh()`;
  the host's calendar refresh calls both the Outlook and Google refreshers.
  `gmail_client` splits scopes: `CALENDAR_SCOPES`/`ALL_SCOPES`, `calendar_scopes_ok`,
  `calendar_configured`, `calendar_setup_hint`, `build_calendar_service`, and
  `authorize(scopes=...)`; `auth` requests both scopes so a Gmail-only token keeps
  working.
- Verification (2026-12-15): `tests/test_google_calendar.py` **18 passed**; full
  suite **1,573 passed, 5 failed** (the same five pre-existing). Live read not run
  (needs the owner's re-consent).
- Flag-off behaviour: unchanged — no Google rows, and `source=all` reads local +
  Outlook only.
- Decisions: 0198.
- Deviations from the plan: the Calendar scope is kept separate from Gmail's
  (not added to the shared `SCOPES`), so Gmail is not broken by the missing scope
  (§5.11).
- Open items: CalDAV (still CAL2's later half); Google writes (read-only here);
  multiple calendars / a `calendars` action; the Meet Join tie-in (CAL5).
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_google_calendar.py -q`.

### Temporary OpenCode delegated-report wait UX — implemented, verification pending (0159)

Incident 017. Temporary adapter-side guard until native code-mode C6 (`code_wait`)
is implemented. This does not claim support for every OpenCode background-task
protocol.

- Flag: none · Branch: `feat/unified-ui-ux-improvements` · Commit: `2084f05` (reviewed 2026-12-06, decision 0160)
- What shipped: OpenCode tracks recognized `task`/agent tool calls and holds the
  final turn signal while they remain outstanding. The same session is resumed
  to synthesize after those calls report. Start/wait/report events are journaled
  and rendered by the improved workspace and mobile through bridge events.
- Verification: not run in this implementation pass; no live OpenCode delegation
  trace or device pass available.
- Verification (review, 2026-12-06, `2084f05`): full suite **1,260 passed, 6
  failed** against the `a23e370` baseline of **1,261 passed, 5 failed**; the new
  failure is `test_thought_count_matches_the_mobile_journal_rule`, caused by
  naming the `activity_event` block `activity.label` instead of `p.event`
  (`workspace-improved.py:2447`). The focused adapter/live-turn suites pass
  (120 passed, 1 pre-existing failure). The commit adds no tests. See decision
  0160 for the proposed one-line fix and the three missing fake-stream cases.
- Flag-off behaviour: no new flag; ordinary turns with no recognized active
  delegation retain the existing completion path.
- Decisions: 0159.
- Fixes applied (2026-12-06, `737e82b`, decision 0160): the `activity_event` block name is
  restored to `p.event`, `phase_for("delegation_wait")` handles an empty agent
  list, and `tests/test_opencode_delegation_wait.py` (5 passed) covers the wait,
  the never-reported failure, an ordinary turn and a non-delegation tool.
- Fix 2 applied (2026-12-06, `58623b1`, decision 0160): the resumed synthesis reads its
  answer from the post-delegation blocks only and raises instead of returning the
  pre-report narration (`tests/test_opencode_delegation_synthesis.py`, 2 passed;
  the empty-synthesis case fails against the pre-fix adapter).
- Deviations from the plan: temporary OpenCode adapter guard rather than native
  C6 task orchestration; decision 0159.
- Open items: validate against a captured OpenCode child-task trace; verify
  workspace and phone live rendering; extend detection if another background
  protocol is present.
- How to verify: run the OpenCode fake-stream cases for root-idle-before-task-
  result, check the live-turn journal for `delegation_wait`, then observe both
  surfaces resume only after the report; live validation is pending.

### CA0 career agent pre-checks — done (0162)

Status: read-only pre-checks complete 2026-12-06; no code. Plan:
`docs/CAREER_AGENT_PLAN.md`.

- Flag: none (read-only phase) · Branch: `feat/career-ca0-prechecks` · Commits: `f6ab79e`
- What shipped: decision 0162 (the §2 corrections and every CA0 UNKNOWN answered
  with `file:line` evidence), the five career tools registered in `docs/TOOLS.md`
  as `planned`, and the owner's answers to D1–D10 (D5 with the fill → review →
  approve → submit / manual-fallback policy).
- Verification (2026-12-06): pytest **1,270 passed, 5 failed** (the known
  pre-existing five); `scripts/eval_memory.py` **41/41**; `scripts/eval_recall.py`
  **11/11**. No code, so nothing to restart.
- Flag-off behaviour: n/a — nothing is registered yet.
- Decisions: 0162.
- Deviations from the plan: decision number **0162**, not 0132 (already taken);
  two findings feed later phases — Exa returns trimmed text (CA2 parses it), and
  `set_tainted` is process-global, so the daily loop must not use it and CA2 must
  add a per-turn reset before interactive reads rely on taint.
- Open items: CA1 (storage + profile) is next; CA2–CA6 follow the plan.
- How to verify: `git show` this commit's docs; `grep -n "FREEDA_CAREER" docs/`.

### CA1 career storage and profile — done (0163)

Status: built 2026-12-06 behind `FREEDA_CAREER` (default off). Plan:
`docs/CAREER_AGENT_PLAN.md`.

- Flag: `FREEDA_CAREER` (default 0) · Branch: `feat/career-ca1-storage` · Commits: `b855df1`
- What shipped: `freeda_core/career/{__init__,profile,store}.py` (owner-only
  `career/` tree: CV, merged preferences, SQLite job store with URL and
  company/title/location dedupe, dismissed jobs never resurrected) and
  `career_tools.py` (`career_profile`: get/set_cv/set_prefs/import_cv/forget,
  one approval card per write, `.md`/`.txt`/`.pdf`/`.docx` import). Registered in
  `agent.py` only when the flag is on; `career_profile` added to
  `SIDE_EFFECT_PATTERNS`.
- Verification (2026-12-06): `tests/test_career_store.py` 9 passed;
  `tests/test_career_profile.py` 13 passed; full suite **1,292 passed, 5 failed**
  (baseline 1,270 passed, 5 failed; the +22 are the new tests).
- Flag-off behaviour: unchanged — the tool is never registered, no file is
  touched. A manual `agent.select_tools` check confirmed the flag gate.
- Decisions: 0163.
- Open items: CA2 (search and scoring) fills `score`/`reasons`; the browser
  profile arrives at CA5.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_store.py tests/test_career_profile.py -q`.

### CA2 career search and scoring — done (0165)

Status: built 2026-12-06 behind `FREEDA_CAREER` (default off). Plan:
`docs/CAREER_AGENT_PLAN.md`.

- Flag: `FREEDA_CAREER` (default 0) · Branch: `feat/career-ca2-search` · Commits: `f46b50d`
- What shipped: `freeda_core/career/search.py` (queries from the preferences;
  tolerant parser for Exa's text output; canonical-URL dedupe; `fence` marks
  postings untrusted; `mark_read_tainted`), `freeda_core/career/score.py` (one
  posting per call, `use_tools=False`, `ephemeral=True`, `utility`; strict JSON
  contract, default score 0 on a bad reply with no retry; `route_ready` via
  `brains.health`), and the `career_jobs` tool (list/show/shortlist/dismiss/
  search_now). `local_qwen_client` gains `reset_turn_taint`, called by `chat` and
  `achat`, closing the CA0 taint finding. `career_jobs` joins `chat`; both career
  tools are side-effect classed.
- Verification (2026-12-06): `tests/test_career_search.py` 5, `tests/test_career_score.py`
  7, `tests/test_career_jobs.py` 8 — all passed; full suite **1,312 passed,
  5 failed** (baseline 1,270/5; the growth is the CA1 + CA2 tests).
- Flag-off behaviour: unchanged — neither career tool is registered.
- Decisions: 0165 (and the CA0 corrections 0162 now implemented).
- Open items: a live Exa run may add fields; scoring is wired for CA3's daily run.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_search.py tests/test_career_score.py tests/test_career_jobs.py -q`.

### CA3 career daily run and briefing — done (0167)

Status: built 2026-12-07 behind `FREEDA_CAREER` (default off). Plan:
`docs/CAREER_AGENT_PLAN.md`.

- Flag: `FREEDA_CAREER` (+ `FREEDA_CAREER_HOUR`, `FREEDA_CAREER_TZ`) · Branch: `feat/career-ca3-daily` · Commits: `a2578cf`
- What shipped: `freeda_core/career/briefing.py` (markdown + JSON sidecar,
  `headline`), `freeda_core/career/daily.py` (`due`/`maybe_run`/`run`: search the
  preferences → upsert → `score.route_ready()` gate → score on `utility` → write
  the briefing → one notice; never an approval card), the `career_briefing` tool
  (`get`, `run_now`) and `mobile_bridge._career_loop` beside `reflection_task`
  (25 s delay, 900 s poll, failures retried, cancelled on shutdown).
- Verification (2026-12-07): `tests/test_career_daily.py` 8 passed; full suite
  **1,320 passed, 5 failed** (baseline 1,270/5; growth is the CA1–CA3 tests).
- Flag-off behaviour: unchanged — the loop does nothing and the tool is not
  registered.
- Decisions: 0167. Companion fix: `9f1bd5b`'s decision record was renumbered to
  0166 in `167b5d5` (see decision 0164).
- Open items: live Exa behaviour is untested (no network in tests); the workspace
  and phone UI are CA6; the shortlist has no fixed cap yet.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_daily.py -q`.

### CA4 career tailoring and the fabrication guard — done (0168)

Status: built 2026-12-07 behind `FREEDA_CAREER` (default off). Plan:
`docs/CAREER_AGENT_PLAN.md`.

- Flag: `FREEDA_CAREER` (default 0) · Branch: `feat/career-ca4-tailor` · Commits: `0178ede`
- What shipped: `freeda_core/career/tailor.py` — one drafting call
  (`use_tools=False`, `ephemeral=True`, tier `main`) returning
  `{"cv_md","cover_md"}`, a deterministic `check()` that flags any employer, year,
  degree, percentage, metric or name absent from the CV (with an `allow` for the
  cover letter's target company/role), and files under
  `career/applications/<job_id>/{job.json,cv.md,cover.md,check.json}` (0700/0600).
  The `career_tailor` tool (`draft`, `show`) is registered behind the flag and
  side-effect classed; a job is marked `tailored` only when the check passes.
- Verification (2026-12-07): `tests/test_career_tailor.py` 10 passed; full suite
  **1,330 passed, 5 failed** (baseline 1,270/5).
- Flag-off behaviour: unchanged — the tool is not registered.
- Decisions: 0168.
- Open items: D6's optional pandoc PDF export (Markdown only for now); the check can
  still flag a legitimate synonym the CV does not carry; drafting was verified live
  2026-12-08 (decision 0175).
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_tailor.py -q`.

### CA5 career browser and apply — done (0169)

Status: built 2026-12-07 behind `FREEDA_CAREER_APPLY` (default off; also needs
`FREEDA_CAREER`). Plan: `docs/CAREER_AGENT_PLAN.md`.

- Flag: `FREEDA_CAREER_APPLY` (default 0) · Branch: `feat/career-ca5-apply` · Commits: `fec2274`
- What shipped: `career_browser.py` — a narrow Playwright wrapper
  (`open`, `goto`, `snapshot_fields`, `snapshot_buttons`, `fill`, `upload`,
  `check`, `screenshot`, `submit`; **no `evaluate`**) with an ATS allowlist and
  LinkedIn/Indeed exclusion, and the `start`/`cancel`/`status` flow: a
  two-approval-card apply that fills from `profile.json` contact fields, the
  tailored `applications/<job_id>/{cv,cover}.md` and the owner's card answers
  only, screenshots the filled form, and submits only after card #2. A tab may be
  left open for the owner. `profile.py` gained a `contact` object; the
  `career_apply` tool is registered behind both career flags and side-effect
  classed; `requirements.txt` pins `playwright`/`greenlet` (decision D8).
- Extension (2026-12-08, 0176): the form's own plain-text questions are drafted
  from `cv.md` (`freeda_core/career/answers.py`) and filled — one `main`-tier
  call, reorder/rephrase only, each answer through `tailor.check`, with
  eligibility/salary/visa/demographic/legal questions refused; custom dropdowns
  (`role=combobox`) are left to the owner, never guessed. `_field_entry` reads
  the page's `<label for>`; GitHub/Website/LinkedIn links match by kind and
  `country` matches only an exact short label. Card #2's "Leave open for me" is
  the edit path. Commit `bb300e4`.
- Verification (2026-12-07): `tests/test_career_apply.py` 19 passed; full suite
  **1,349 passed, 5 failed** (baseline 1,330/5; growth is the CA5 tests); evals
  `eval_memory` 41/41, `eval_recall` 11/11 (unchanged). One headless live check
  against a local static form passed.
- Verification (2026-12-08, 0176): `tests/test_career_apply.py` **30 passed**;
  full suite **1,416 passed, 5 failed** (the same 5 pre-existing). Live
  pre-check (headless, read-only) on the Canonical Greenhouse form: 6 fields
  fill (contact, résumé, LinkedIn), 5 free-text questions are drafted, 17 custom
  dropdowns are left to the owner.
- Flag-off behaviour: unchanged — the tool is not registered and no browser opens.
- Decisions: 0169, 0176 (records the D8 install; answer drafting and link matching).
- Deviations from the plan: none in module layout (root `career_browser.py` per
  §3); card #2's approve button counts as the submit option.
- Open items: real multi-step ATS pages are untested (the live check used a local
  form); tailored files are Markdown, so an ATS that requires PDF is not served
  (D6's optional pandoc export); the workspace/phone review UI is CA6.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_apply.py -q`.

### CA6 career UI — desktop Home slice done (0172)

Status: desktop Home slice built 2026-12-07 behind `FREEDA_CAREER` (default off);
the mobile endpoint and phone card remain open. Plan: `docs/CAREER_AGENT_PLAN.md`.

- Flag: `FREEDA_CAREER` (default 0) · Branch: `feat/career-ca6-ui` · Commits: `0c912ff`
- What shipped: `workspace._career_html()` fills the existing Home
  `career-briefing-card` (score gauge, match count, top role, reasons drawer,
  status) and a new `career-pipeline-card` from `career.store` and the daily
  `briefing`. `WorkspaceApi.career_shortlist` / `career_dismiss` persist a job's
  state; the Home iframe posts `{freeda:'career', action, id}` and
  `workspace_improvements.html` routes it to the API, then re-renders `home_html`.
- Verification (2026-12-07): `tests/test_career_home.py` **6 passed**; full suite
  **1,389 passed, 5 failed** (the same 5 pre-existing failures). No live desktop
  window was opened.
- Extension (2026-12-09, 0177): `_career_html()` adds a **Shortlisted roles**
  widget (`#career-shortlisted-card`) with one briefing-style card per
  `shortlisted`/`tailored`/`applied` job (score ring, title, state), ordered by
  score; a role appears when shortlisted. Each card ends with a collapsed
  "+ About This Role" `<details>` (company, location, source, reasons, link).
  Commit `e1ef460`; `tests/test_career_home.py` **10 passed**; full suite
  **1,420 passed, 5 failed**.
- Correction (2026-12-09, 0179): the per-role cards render inside
  `#career-briefing-card` (before its action row); the separate
  `#career-shortlisted-card` widget was removed. Commit `cccbf12`;
  `tests/test_career_home.py` **14 passed**.
- Flag-off behaviour: unchanged — both widgets render an "off" state and no
  career file or database is touched.
- Decisions: 0172, 0177 (placement superseded by 0179).
- Open items: the mobile endpoint (`career.briefing`) and phone card; the static
  "Career Apply" approval card in Home is still demo markup (a real apply goes
  through the approvals broker from the chat/tool path); no live UI pass yet.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_home.py -q`.

### CA7 career job sources — link paste + email inbox done (0173)

Status: built 2026-12-07 behind `FREEDA_CAREER` (default off). Plan:
`docs/CAREER_AGENT_PLAN.md`.

- Flag: `FREEDA_CAREER` (default 0); email source `FREEDA_CAREER_EMAIL` (default 0) · Branch: `feat/career-ca6-ui` · Commits: `6ec0ed6`, `d731e33`
- What shipped: `freeda_core/career/link.py` (`add`: fetch a posting's
  description with `exa_fetch`, plain HTTP for `og:`/JSON-LD metadata, tidy a
  Greenhouse board token, score from the stored description) and
  `freeda_core/career/inbox.py` (`scan`: the Gmail job-alert query, a
  job-board/ATS link filter, quoted-role titles, seen-message tracking). The store
  keeps each posting's `description` (new column, migrated in place); scoring uses
  it and `career_jobs rescore` re-scores from it with no fetch. The `career_jobs`
  tool gains `add_link`, `from_email` and `rescore`; the inbox is pulled into
  `daily.run` behind `FREEDA_CAREER_EMAIL`; the Home career-pipeline widget gains
  a "paste a job link" field.
- Verification (2026-12-07): `tests/test_career_link.py` (4),
  `tests/test_career_inbox.py` (5), plus the store/daily suites (27) passed; full
  suite **1,401 passed, 5 failed** (the same 5 pre-existing). Live: the Canonical
  Greenhouse link added and scored; its Exa description (5,708 chars) persisted
  and re-scored to `63` (`briefed`) with no re-fetch; the inbox scan produced
  **19** LinkedIn leads.
- Flag-off behaviour: unchanged — neither action is reachable and the daily run
  does not read mail.
- Decisions: 0173, 0174.
- Open items: email leads link to LinkedIn (manual apply); no live UI pass for the
  paste field.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_link.py tests/test_career_inbox.py -q`.

### CA8 career role workspace — done (0178–0183)

Status: CA8.1–CA8.4 (modal + About, on-demand insights, editable job-local drafts
with re-check/Apply, headless form preview/edit with overrides) built
2026-12-09–11 behind `FREEDA_CAREER` (default off); a Tailor button for
un-tailored roles and multi-page forms remain. Plan: `docs/CAREER_AGENT_PLAN.md` §10.

- Progress (recorded 2026-12-11):
  - CA8.1 — role modal + deterministic About tab — `14d56a5` (0178)
  - placement fix — per-role cards render in the briefing widget — `cccbf12` (0179)
  - reload fix — the host no longer reloads Home for a read-only detail — `8b62b28` (0180)
  - CA8.2 — generate role insights on demand (cached) — `f1b92c8` (0181)
  - CA8.3 — edit job-local drafts, re-check, Apply — `10b8c28` (0182)
  - CA8.4 — headless form preview/edit + owner overrides — `ae3ed03` (0183)
  - Flag-off unchanged every slice; each slice has a matching `docs:` commit.
  - Last full run (2026-12-09): **1,449 passed, 5 failed** (the same 5 pre-existing).
- Flag: `FREEDA_CAREER` (default 0) · Branch: `feat/career-ca6-ui` · Commits:
  `14d56a5`, `cccbf12`, `8b62b28`, `f1b92c8`, `10b8c28`, `ae3ed03`
- What shipped: `WorkspaceApi.career_role_detail(job_id)` returns the
  deterministic About payload (identity, score/state, source, posted, match
  reasons, draft check, tailored flag, files). "+ About This Role" is a button
  opening a modal in `workspace_home.html` (tab bar + About tab); the Home iframe
  requests detail over postMessage and the host replies with
  `career_role_detail`. Later slices add on-demand insights (0181), editable
  job-local drafts with re-check and Apply (0182), and the headless form
  preview/edit (0183) — see the per-phase bullets below.
- Verification (2026-12-09): `tests/test_career_home.py` **14 passed**; full
  suite **1,424 passed, 5 failed** (the same 5 pre-existing). `node --check` on
  the Home script OK; the live Canonical detail is tailored with files.
- Flag-off behaviour: unchanged — the detail call refuses and the modal is inert.
- Decisions: 0178, 0180, 0181, 0182, 0183.
- Fix (2026-12-09, 0180): the host's post-message `home_html` re-render reloaded
  the Home iframe and closed the About modal; the read-only `detail` request now
  returns before that re-render. Commit `8b62b28`.
- CA8.2 (2026-12-09, 0181): `freeda_core/career/insights.py` makes one
  `utility`-tier call returning a labelled salary range (estimate unless the
  posting states one), a day in the role, gaps, learn/improve, pros and cons,
  cached in `applications/<id>/insights.json` (0600). The modal's
  Generate/Regenerate button runs it on click; the role detail carries any cache
  on open, and the host reply returns before the Home re-render. Commits
  `f1b92c8`. Tests `tests/test_career_insights.py` **6**,
  `tests/test_career_home.py` **18**; full suite **1,434 passed, 5 failed**.
- CA8.3 (2026-12-09, 0182): `tailor.write_draft` writes job-local
  `cv.md`/`cover.md` (0600; master CV untouched) and `tailor.recheck` re-runs the
  check, updating `check.json` and state (`tailored`, or `shortlisted` when a
  flagged edit would fail Apply). `WorkspaceApi.career_save_drafts` writes and
  re-checks; `career_apply_start` launches the existing two-card flow in a
  background thread (needs `FREEDA_CAREER_APPLY`). The modal's Tailored tab
  offers editable drafts, Save & re-check, and Apply. Commit `10b8c28`. Tests
  `tests/test_career_tailor.py` +3, `tests/test_career_home.py` +4; full suite
  **1,441 passed, 5 failed**.
- CA8.4 (2026-12-09, 0183): `career_browser.preview` snapshots the form in a
  throwaway headless context and caches `applications/<id>/form.json` (0600) —
  no fill, no submit, LinkedIn/Indeed skipped. `_apply_overrides` lets a typed
  value replace the plan; `start(..., overrides=...)` types them.
  `WorkspaceApi.career_preview_form` returns the refreshed detail; the modal's
  Form tab previews, edits and Runs the application. Commit `ae3ed03`. Tests
  `tests/test_career_form.py` **5**, `test_career_apply.py` +2,
  `test_career_home.py` +1; full suite **1,449 passed, 5 failed**. Live headless
  snapshot: 42 fields, 6 fills, 12 blank, 24 skipped.
- Fix (2026-12-20, 0238): the extracted `wsapi_career` leaf restored missing
  runtime imports found by CI static checks; regression tests now cover cached
  `form.json` and JSON-string apply overrides. `tests/test_career_home.py`
  **25 passed**; full suite **1,842 passed**.
- Open items: a "Tailor this role" button for a not-yet-tailored role (run
  `career_tailor draft` from the modal) is not built; multi-page forms; optional
  auto-preview on modal open; model-drafted suggestions for blank free-text.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_career_home.py tests/test_career_form.py -q`.

### Home Gmail inbox widget — done (0185)

Status: built 2026-12-11 behind `FREEDA_HOME_INBOX` (default off). Plan:
`docs/HOME_INBOX_WIDGET_PLAN.md` (revision 0.1; two deviations recorded below).

- Flag: `FREEDA_HOME_INBOX` (default 0) · Branch: `feat/config-modes-json` ·
  Commits: `4e32f1f`
- What shipped: new `gmail_inbox.py` (`enabled` / `available` / `setup_hint` /
  `items` / `fetch`; newest unread, `in:inbox is:unread`; metadata only; never
  raises, returning `([], reason)`). `recent_updates.EmailSource.fetch` reads
  through it, so there is one list-and-get implementation (it keeps its own
  `EMAIL_NEEDS_ACTION_QUERY`). `workspace.py` renders the card from a 120 s module
  cache (`_gmail_inbox_html`, `_inbox_cache_fetch`, `WorkspaceApi.inbox_refresh`)
  so `home_html()` never calls Gmail on the UI thread. The existing
  `email-inbox-card` gains a live body in its **"Needs a reply" column** — real
  unread rows (subject, sender · snippet, relative age, link to Gmail), a Refresh
  button, and loading / setup / "all caught up" notes — while the card's
  Folders/Categories/Filters columns and toggles stay in place; the host
  (`workspace_improvements.html`) bridges the iframe's `inbox` message to
  `inbox_refresh` and re-renders.
- Verification (2026-12-11): `tests/test_home_inbox.py` **12 passed** plus additions
  to `tests/test_workspace_improved.py`; full suite **1,479 passed, 5 failed** (the
  same five pre-existing). No live Gmail call in the suite.
- Flag-off behaviour: unchanged — the card keeps its demo body ("3 Unread", the
  Folders/Categories/Filters columns) and `inbox_refresh` is a no-op.
- Decisions: 0185.
- Deviations from the plan: the real list fills the existing card rather than a new
  `#inbox-widget-card` (§4.4), and refresh is pull-based through the host bridge
  rather than a server-side background thread (§4.3). Both are the owner's choice
  (0185).
- Open items: the hero chip / `/inbox` slash item / telemetry link keep their mock
  popups (not converted); no in-app read (a row opens Gmail); the folder/category
  counts are not fetched from Gmail.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_home_inbox.py tests/test_workspace_improved.py -q`.

### Home inbox follow-ons — Outlook, expandable list, Gmail fix, fair merge, periodic Home refresh — done (0193–0197)

Status: built 2026-12-14 → 2026-12-15 on `feat/home-inbox` — the inbox branches
(`feat/home-inbox-widget`, `feat/home-inbox-outlook`, `feat/home-inbox-expandable`,
`fix/gmail-read-timeout`, the two `docs/home-inbox-*` plan branches) consolidated
into this one branch. Plan: `docs/HOME_INBOX_WIDGET_PLAN.md` §12–§15.

- Flags: none new (`FREEDA_HOME_INBOX` + `FREEDA_OFFICE_365`).
- Commits: `7487e13`, `d447098` (Outlook, 0193); `61102cf`, `0e8c1f1` (expandable,
  0194); `a156511`, `42cdd9e` (Gmail read fix, 0195); `4e00783` (fair merge +
  reconnect hint, 0196); the Home refresh timer (0197); consolidation merges
  `072cbdb`, `8fa5518`.
- What shipped: the card reads the Outlook inbox too (`outlook_inbox.py` over
  `o365_list_mail`); the merged list expands 5 → "Show more" → scrollable 15 with
  the state remembered; Gmail reads are bounded and retried; the two inboxes are
  interleaved so neither crowds the other off the cap; a rejected Gmail sign-in
  shows a "Gmail needs reconnecting" hint (`gmail_client.ReauthRequired`); and the
  Home view re-renders on a visibility-gated 60 s timer so the pull-based caches
  are re-read while it is open.
- Verification (2026-12-15): `tests/test_home_inbox.py` + `tests/test_gmail_auth.py`
  **42 passed**, `tests/test_workspace_improved.py` +1; full suite **1,555 passed,
  5 failed** (the same five pre-existing).
- Flag-off behaviour: unchanged.
- Decisions: 0193, 0194, 0195, 0196, 0197.
- Deviations from the plan: §14 supersedes §13.2's "sort by time, cap 15" merge with
  a fair per-source interleave (0196).
- Open items: none from these; the widget stays owner-only, read-only metadata.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_home_inbox.py tests/test_gmail_auth.py tests/test_workspace_improved.py -q`.

### Outlook mail in the email tool (middle path) — reads + card-gated writes done (0187, 0188)

Status: built 2026-12-11 behind `FREEDA_OFFICE_365` (default off): the M365
transport once, and the Outlook account in the `email` tool — reads and
card-gated writes. Only the broader `office_365` tool remains. Plan:
`docs/OFFICE_365_TOOL_PLAN.md` (§5 middle path). Prerequisite `office-connect`
signed in (decisions 0186–0188).

- Flag: `FREEDA_OFFICE_365` (default 0) · Branch: `feat/config-modes-json` ·
  Commits: `37eeb3c`, `7fd0f07`
- What shipped: `mcp_stdio.py` (one shared stdio `MCPSession`: loop +
  `ClientSession`, reconnect-once, `run_blocking`, `flatten`), `m365_session.py`
  (the M365 transport: `enabled`/`available`/`keyfile`/`launcher`/`call`/
  `call_text`/`tools`, spawning `office-connect … --permission-level all` with a
  clean env), `m365_mail.py` (`OutlookMail`: reads search/read/labels/profile and
  writes send/draft/reply/apply, each write behind `approvals.request_approval`).
  `email_providers.availability()` gains `outlook`; `email_tool` gains
  `account=gmail|outlook` and routes reads/writes to the Outlook backend
  (owner-only; `recipient` stays on Gmail). `reply` is send-only, `thread` is
  refused, `profile` uses `o365_check_connection` (get_profile is broken),
  `star`/`unstar` unsupported.
- Prerequisite fix: the office-connect MCP server crashed under `mcp` 2.3.0
  (`'Server' object has no attribute 'list_tools'`); the pipx venv's `mcp` is
  pinned to `<2` (→ 1.30.0).
- Verification (2026-12-11): `tests/test_m365_mail.py` (**25 passed**) with a
  stubbed transport + approvals; live read smokes through the email tool
  (connection, search, profile; 46 tools); full suite **1,506 passed, 5 failed**
  (the same five pre-existing).
- Flag-off behaviour: unchanged — `account=outlook` is refused with an "off" hint;
  the `email` tool's Gmail/Brevo paths are untouched.
- Decisions: 0186, 0187, 0188.
- Open items: the broader `office_365` tool (calendar / Teams / files) on the same
  session; a `thread` lookup (office-connect has no conversation endpoint); taint
  marking for M365 content; the plan's §8 decisions (query language, send tier,
  account default).
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_m365_mail.py -q`;
  then with `FREEDA_OFFICE_365=1`, `email(action=search, account=outlook, query=…)`.

### Outlook calendar in the calendar tool — reads, card-gated writes, Home widget done (0189, 0190)

Status: built 2026-12-11 behind `FREEDA_OFFICE_365` (default off). The `calendar`
tool reads and writes (behind a card) the Microsoft 365 calendars, and the Home
Calendar & Meetings widget shows the merged agenda. Plan:
`docs/OFFICE_365_TOOL_PLAN.md` (§5 middle path).

- Flag: `FREEDA_OFFICE_365` (default 0) · Branch: `feat/config-modes-json` ·
  Commits: `040c93a`, `2f6968a`
- What shipped: `calendar_tools.CalendarTool` gains `source=local|outlook|all`
  (default all) and `action=calendars`; `today`/`upcoming`/`list` merge the local
  agenda with the Outlook events (flag off → local only). `add`/`edit` with
  `source=outlook` create/update an M365 event behind `approvals.request_approval`
  (kind `office_calendar`); `delete` is refused (no office-connect tool). New
  `m365_calendar.py` (reads `o365_list_calendars` / `o365_get_events`; writes
  `o365_create_event` / `o365_update_event`), rendering local-time lines and never
  the body (converted from UTC). The Home widget (`workspace._calendar_html`)
  merges today's Outlook events from a 120 s cache, refreshed via the host bridge
  (`WorkspaceApi.outlook_calendar_refresh`).
- Verification (2026-12-11): `tests/test_m365_calendar.py` (**19 passed**) plus
  `tests/test_workspace_improved.py`; a live read (calendars, `today` merged); full
  suite **1,526 passed, 5 failed** (the same five pre-existing).
- Flag-off behaviour: unchanged — `source=all` stays local; `source=outlook` /
  `action=calendars` and Outlook writes are refused with an "off" hint; the widget
  shows no Outlook rows.
- Decisions: 0187, 0188, 0189, 0190.
- Open items: delete / recurrence for Outlook events (no office-connect tool); the
  widget covers today only; the broader `office_365` tool (Teams / files).
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_m365_calendar.py -q`;
  then with `FREEDA_OFFICE_365=1`, `calendar(action=today)` / `calendar(action=calendars)`
  / `calendar(action=add, source=outlook, …)`.

### Home inbox Gmail read resilience — serialize, rebuild, batch — done (0200)

Status: built 2026-12-16. Fixes the recurring
"Could not read Gmail: SSLError: [SSL] record layer failure (_ssl.c:2580)".

- Flag: none (a fix to the existing `FREEDA_HOME_INBOX` feature) · Branch:
  `fix/home-inbox-gmail-ssl` · Commits: `2fa20ab`
- What shipped: `gmail_inbox.fetch` serialises every Gmail read under a
  process-wide `_FETCH_LOCK` and, on a transport error, calls the new
  `gmail_client.reset_service()` (closes the cached HTTP client, clears the cache)
  before the retry, so attempt 2 opens a fresh connection. `gmail_inbox._messages_metadata`
  batches the per-message metadata gets into one request via
  `users.new_batch_http_request()` (falls back to one `get` each without batch
  support). `workspace._inbox_cache_fetch` keeps the last good rows on a failed
  read and records the reason ("Gmail refresh failed: …").
- Verification (2026-12-16): `tests/test_home_inbox.py` (**+6**);
  `tests/test_gmail_auth.py`; full suite **1,581 passed, 6 failed** (the same six
  pre-existing on `main`). Live read **not run** — needs the network and the timing.
- Flag-off behaviour: unchanged (no flag; the feature's flag-off path is untouched).
- Decisions: 0200.
- Deviations from the plan: none.
- Open items: the `email` tool and the career inbox still build their own service
  without the lock; Outlook's inbox cache keeps its old behaviour.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_home_inbox.py -q`;
  then with `FREEDA_HOME_INBOX=1`, tap Refresh and confirm the rows stay on failure.

### AK0–AK4 — AK5 as Freeda's internal project-management tool   [status: in progress]

- Flag: `FREEDA_AK5` (default 0) · Branch: `feat/task-planner-enhancements` · Commits: `60cce80`
- What shipped: AK1 `freeda_core/tasks.py` stores an optional ticket link;
  `freeda_core/ak5.py` wraps the AK5 CLI (argument arrays, no shell, bounded calls,
  redacted output, exit-code mapping, deliverable staging); `task_planner` gains the
  gated `board`, `ticket`, `next`, `claim`, `heartbeat`, `release`, `submit`,
  `delegate`, `block`, `link` and `unlink` actions. AK2 adds ticket badges and an
  opt-in read-only board card to the existing Home tasks widget. AK3 adds an opt-in
  daily private board briefing and one bridge notice. No new tool or mode.
- Verification (2026-12-16): new `tests/test_ak5.py` (**32 passed**); full suite
  **1,608 passed, 5 failed** (the same five pre-existing). Live AK5 commands were
  **not** run — `command -v ak5` finds no executable, so live CLI 2.x behavior and
  role checks are UNKNOWN.
- Flag-off behaviour: unchanged — AK5 actions return an off hint, ticket fields stay
  optional, and the Home/bridge AK5 surfaces are empty/inactive with `FREEDA_AK5=0`.
- Decisions: 0199, 0201.
- Deviations from the plan: AK4 is deferred (decision 0201) — the local approvals
  broker cannot supply AK5's human credential and Freeda must remain a worker.
- Open items: AK0 (install/start AK5 and register the worker profile); live CLI 2.x
  argument/JSON compatibility; an auditable human-approval path for AK4.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_ak5.py -q`; then,
  with AK5 configured, use a scripted fake CLI first, compare `FREEDA_AK5=0` vs `=1`,
  and run live checks only with the owner-approved worker profile.

### DB0–DB4 — Daily brief (08:00 EAT, deterministic)   [status: done]

- Flag: `FREEDA_DAILY_BRIEF` (default 0) · Branch: `feat/daily-brief` · Commits: `f7ca7d0`
- What shipped: `freeda_core/brief.py` composes a deterministic brief (approvals, inbox,
  calendar, career, reflection) and writes it to `<principal_root>/briefs/<day>.md` (0600)
  once a day after `FREEDA_BRIEF_HOUR` (default 8, `Africa/Nairobi`); `mobile_bridge._brief_loop`
  runs it (career agent first when due) and emits one banner notice; the Home page gains a
  `<!--FREEDA_BRIEF-->` card (`workspace._brief_card_html`); a read-only owner-only `brief`
  tool reads it back; `approvals.ApprovalBroker.pending_count` feeds the Approvals line.
- Verification (2026-12-16): new `tests/test_brief.py` (**23 passed**); full suite
  **1,636 passed, 6 failed** (the same six pre-existing on `main`, confirmed on the clean
  plan branch). No live run needed (deterministic, no model call).
- Flag-off behaviour: unchanged — with `FREEDA_DAILY_BRIEF=0` the loop does nothing, no
  banner is sent, and the Home card is empty (`_brief_card_html()` returns "").
- Decisions: 0202.
- Deviations from the plan: the read-back surface (plan §9 Q1) is a new read-only `brief`
  tool rather than an action on an existing tool.
- Open items: the phone banner depends on the open R2.1 notice handler; retention; one
  total vs the card+proposal split for Approvals.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_brief.py -q`.

### DB5 — Daily-brief clocked refresh, Home notification and reminders   [status: done]
- Flag: `FREEDA_BRIEF_REFRESH` / `FREEDA_BRIEF_NOTIFY` / `FREEDA_BRIEF_REMINDERS` (default `0`), plus
  `FREEDA_IHSAN_SCAN_REMINDERS` (default `0`) · Branch: `feat/brief-refresh-notify` · Commits: `b3505fd`
- What shipped: `brief.refresh()` re-composes today's brief on the loop's tick and rewrites
  `briefs/<day>.md` only when a fingerprint of the meaningful sections changes; `brief.maybe_run()`
  can raise one Home notification (`notifications.add`) and add a `source`-deduped reminder for the
  approvals backlog; `mobile_bridge._brief_loop` calls the refresh and sleeps `brief.loop_interval()`;
  the Ihsan scan adds one reminder per new flagged mail behind `FREEDA_IHSAN_SCAN_REMINDERS`.
- Verification (2026-12-17): new `tests/test_brief_refresh.py` (**11 passed**) +
  `tests/test_ihsan_scan_reminders.py` (**6 passed**); full suite **1,775 passed / 5 pre-existing
  failed** (baseline 1,758 / 5 at `f6e0fa0`); `ruff` clean; no live run (deterministic, no model call).
- Flag-off behaviour: unchanged — with the master or capability flags off the brief writes once a day
  as before, the loop sleeps 900 s, and the scan adds no reminder
  (`test_master_flag_off_writes_and_capabilities_stay_quiet`, `test_no_capability_flags_changes_nothing`,
  `test_flag_off_adds_no_reminder`).
- Decisions: 0229, 0230.
- Deviations from the plan: the brief's notification and reminder are separate default-off flags rather
  than folded into the refresh flag; the calendar "prep" reminder rule is deferred (the calendar section
  carries no start times).
- Open items: a due reminder still needs the `_reminders_loop` (EV2, `docs/REMINDER_EVENTS_PLAN.md`) to
  banner; the approvals backlog is the only brief rule shipped so far; refresh network cost is bounded by
  the 900 s default.
- How to verify: `PYTHONPATH=. .venv/bin/python -m pytest tests/test_brief_refresh.py tests/test_ihsan_scan_reminders.py -q`.

### DD0–DD5 — DeskDive desktop control   [status: planned]
- Flag: `FREEDA_DESKDIVE` (default `0`) · Branch: `docs/deskdive-plan` (plan only; no code yet) · Commits: none
- What shipped: plan only — `docs/DESKDIVE_PLAN.md` (grounded 2026-12-18 at `734ffbd`): one owner-gated
  `deskdive` tool over DeskDive's stdio MCP server via `mcp_stdio.MCPSession`, approval per call, never
  bypassing DeskDive's local Confirm gate; Mac surfaces only in v1; supersedes the Open Skydive plan.
- Verification (2026-12-18): read-only grounding; no tests yet (nothing built). Full suite at `734ffbd`:
  **1,778 passed / 5 pre-existing failed**.
- Flag-off behaviour: unchanged (no code).
- Decisions: 0231 (supersedes 0211).
- Deviations from the plan: none (plan not started).
- Open items: DD0 probe (DeskDive install, `tools/list`, Confirm-gate shape, macOS/arm64 permissions);
  owner answers to plan §11 Q1–Q5.
- How to verify: read `docs/DESKDIVE_PLAN.md`.

### Turn-lifecycle race audit   [status: planned]
- Flag: none (documentation only) · Branch: `feat/turn-lifecycle-plan` · Commits: none yet
- What shipped: audit only — `docs/TURN_LIFECYCLE_RACE_CONDITIONS.md` catalogues eleven
  races in the shared live-turn lifecycle with per-line evidence at `b319035` (2026-12-20):
  dropped `idempotencyKey` plus a check-then-acquire duplicate-send window (R1), pid-reuse
  defeating stale detection (R2), no cross-surface single-active-turn enforcement per
  conversation (R3), one-shot consumed stop markers (R4), stream records that can land
  after the finish record (R5), duplicate reconciler finishes (R6), snapshot-before-journal
  write ordering (R7), non-idempotent `since` replay for tool blocks (R8), prompt-text
  reconciliation matching on the phone (R9), poll-versus-socket regression flicker (R10),
  and smaller structural notes (R11). No code changed.
- Verification (2026-12-20): read-only audit; no tests run because nothing was built.
- Flag-off behaviour: unchanged (no code).
- Decisions: 0239.
- Deviations from the plan: none (audit is the plan's first step).
- Open items: the fixes themselves, in the documented order R1 → R3 → R2 → R4 → R5/R6 →
  R8/R9/R10 → R7/R11, each with a regression test proving the flag-off path unchanged.
- How to verify: read `docs/TURN_LIFECYCLE_RACE_CONDITIONS.md`; each cited line was
  re-grepped against `b319035` on 2026-12-20.

### PR integration sweep — PRs #1-#4   [status: done]
- Flag: none added or changed · Branch: `merge/prs-1-4-to-main` · Commits: integration merges `eea8da4`, `e2e6d57`, `366afd5`, `14b2db3`, `5e2a15f`, `f14ac17`
- What shipped: merged PR #1 (`dab0882`, repository restructure), PR #2 (`dc7a166`, Ihsan persona controlbook/dashboard), PR #3 (`e8ea547`, turn-lifecycle race audit) and PR #4 (`b89a4d4`, controlbook rev 0.3) in dependency/change order. Append-only documentation ledgers were unioned; the workspace surface conflict preserved PR #2's newer item-panel behaviour. Validation exposed and fixed the time-sensitive calendar agenda test by pinning its clock; no runtime behaviour changed.
- Verification (2026-12-27): targeted merge/Ihsan/workspace tests **140 passed**; full suite **1,865 passed**; evals `eval_memory` **41/41** and `eval_recall` **11/11**; Ihsan acceptance harness **17/17**; phases **0-9 complete**; Ruff, compileall, file-length check (**540 files**) and `git diff --check` clean.
- Flag-off behaviour: unchanged. The Ihsan persona package remains offline-only; no runtime flags were added or flipped.
- Decisions: 0252.
- Deviations from the plan: none for the integration itself. A concurrent writer merged `origin/fix/default-session-listing` into the same integration branch and pushed it while validation was underway; its own decision is 0251 and it was retained rather than overwritten.
- Open items: owner restarts for the desktop workspace and mobile bridge so already-running processes load the merged code; the turn-lifecycle fixes and Ihsan D7 remain open in their own plans.
- How to verify: `FISH_AUDIO_TOKEN=ci-dummy-token PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`; `PYTHONPATH=. .venv/bin/python scripts/eval_memory.py`; `PYTHONPATH=. .venv/bin/python scripts/eval_recall.py`; `PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_personas --acceptance`.
