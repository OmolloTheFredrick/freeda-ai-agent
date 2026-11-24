# Freeda Memory Tiers — Grounded Implementation Plan

Date: 2026-11-22 (rev 1)
Basis: `docs/FREEDA_MEMORY_TIERS.md` ("the tiers doc"), grounded against the repository.
Companion: `docs/IMPLEMENTATION_PLAN.md` ("the base plan", rev 2). This plan **extends** it; it does not replace it.
Authority: this document is authoritative over the tiers doc where the code says otherwise. Every "today" claim in the tiers doc was re-checked; where it was right it is restated with `file:line` evidence, and the four places it was imprecise are corrected in §2.

> Scope guard: owner-only-first, unchanged from the base plan. Every memory tier carries `principal`, `scope` and provenance from day one and their enforcement paths are built and tested, but no UI is built for principals that do not exist. Non-owner identity stays deferred (base plan Phase 9).

## 0. Verdict

The four-tier design is **sound, correctly scoped, and it composes with the base plan**. It is not a competing plan: it is the "what happens to the information" layer on top of the base plan's "where the information lives" layer (archive, sessions, principals). Build it as **M-phases that slot in behind the base plan's Phases 3–5**, not as a parallel track.

Findings from grounding:

1. **5 of 6 "what exists today" claims are exactly right** (working memory, long-term recall backend, skills, session summaries, the "tiers do not talk to each other" conclusion). Evidence in §1.
2. **The key VERIFY is resolved — and it goes against keeping aimemory as the primary store.** aimemory's schema is `memories(id, content, tags(JSON), source, created_at, updated_at)` only. It cannot hold `kind`, `scope`, `status`, `salience`, `use_count`, `last_used`, `expires` or `superseded_by`. The tiers doc's own fallback therefore applies: build `mem`, migrate aimemory into it, keep aimemory as an alias for one release. §2.1.
3. **Working memory is worse than "one file for all sessions": switching sessions *erases* it.** `begin_session` rewrites the file whenever the session marker differs (`identity_tools.py:57-61`, `_ensure_working_unlocked` `:106-109`). So W3 ("switch away and back restores it") has no current bottom to build on and the tier is the right first M-phase. §2.2.
4. **Two integration points the tiers doc omits** and the base plan already flags: the per-mode allowlist (`context.DEFAULT_MODE_TOOL_NAMES`, Gate 1 of `policy.decide`) and the tool registration seam (`agent.select_tools`, the `ordered.extend(...)` block). New tools must be added in both or they are invisible. §5.

Recommendation: record the four decisions in §2, then build **M0 → M1** immediately after base-plan Phase 3, keeping base-plan Phases 2–5 ahead of M2+. The tiers doc's §11 scenarios are already tagged to M-phases and become the acceptance suite; §12's `eval_memory.py` is the harness.

## 1. What exists today — verified

| Capability | Tiers doc claim | Verified reality | Gap confirmed |
| --- | --- | --- | --- |
| Working memory | `working_memory_add/get/clear` in `identity_tools.py`; one global `~/.pyclaw/freeda_working.md`; `begin_session` resets; trimmed by lines/chars | Exactly so: tools `identity_tools.py:457,492,515`; file + constants `:30-38`; `begin_session` `:57-61`; `_trim_working` drops oldest lines `:112-129` | Yes — one file for all sessions, unstructured `- line` entries, nothing survives compaction, nothing promotes to long-term |
| Long-term recall | `memory_add`/`memory_search` over the aimemory MCP server (SQLite FTS5) | Exactly so: `freeda_memory.py:1-9` spawns `python -m aimemory_mcp.server`; DB at `./recall/aimemory.db` (`:28-34`); tools `:211` (`memory_search`), `:246` (`memory_add`) | Yes — flat rows, no kind/scope/source-pointer/use-count/supersession; see §2.1 |
| Identity & contacts | `identity_get/add`, contacts tools; Phase 2 splits them | Exactly so: `identity_tools.py:326,342,394,425`; base plan Phase 2 owns the split | Not this plan's job |
| Skills | `skill_read/add/used`; active skills listed in the system prompt by id + "use when"; outcomes logged but change nothing; no suggestion; no detection | Exactly so: paths `skill_tools.py:53-58`; `prompt_block()` `:293-319`; tools `:530,575,656`; outcomes via `_log`/`recent_outcomes` `:322-345`; `promote/demote/remove` exist as functions `:443,462,470` but are **not** exposed as tools | Yes — no match/suggest step, no stats, no candidate detection |
| Session summaries | `session_summarise/list/read/search`; manual; not tied to working/long-term | Exactly so: `session_tools.py:118,217,251,283`; index at `~/.pyclaw/freeda_sessions/index.md` (`:24-32`); `_list_sessions` globs `~/.pyclaw/sessions/*.jsonl` (`:106-112`) | Yes |
| Tiers talk to each other | "Nothing flows short→working, working→long, experience→skills; nothing is recalled unless she calls a tool" | Confirmed against `agent.py`: the only memory wiring is `select_tools` `:176-206` (static tool list) and `run_agent`→`begin_session` `:615-627` | Yes — this is the whole point of the plan |

## 2. Corrections and decisions to record

Each is a `docs/decisions/` record before the M-phase that depends on it.

### 2.1 aimemory cannot store the required metadata (resolves the tiers doc VERIFY)

Verified schema (`aimemory_mcp` 1.7.0):

```
memories(id INTEGER PK, content TEXT, tags TEXT DEFAULT '[]' /* JSON */,
         source TEXT, created_at TEXT, updated_at TEXT)
memories_fts(content, tags, source, content='memories', content_rowid='id')
```

`save_memory(content, tags, source)` (`storage.py:84`), `search_memories(query, limit)` (`storage.py:102`) take no other fields. There is **no place** for `kind`, `scope`, `status`, `confidence`, `salience`, `use_count`, `last_used`, `expires` or `superseded_by`. Outcome: build the `mem` store (§4.1), migrate `./recall/aimemory.db` rows in as `kind='fact'`, `status='active'`, and keep `memory_add`/`memory_search` as logged aliases for one release. Decision record `0005-aimemory-metadata`.

### 2.2 Working file: path and reset semantics

Current file is `~/.pyclaw/freeda_working.md` — **not** under `~/.freeda` — and it is *rewritten* on session change, so notes do not survive a switch (not merely "shared"). Target: `paths.principal_root(pid) / "working" / f"{session_id}.md"` (base plan §5 places new state under `freeda_core/paths.py`). Decision record `0006-working-memory-location`. Also decide: legacy `freeda_working.md` is read once at M0 and imported into the active session's file, then left untouched.

### 2.3 Session identity is a base-plan Phase 3 prerequisite

The tiers doc says "one file per logical session" and relies on session ids (W2/W3, E1). Today `session_tools` uses PyClaw `~/.pyclaw/sessions/*.jsonl` stems and `sessions.json` uses opaque 12-hex keys (base plan §4.2). **M0 must consume the base-plan Phase 3 session model** (opaque key + `kind`/`visibility`/`principal`), not invent a second id. This makes M0's real dependency "base Phase 3", matching the tiers doc's "M0 depends on Spec v2 phase 3".

### 2.4 Tool visibility is two gates, not one

A new tool reaches the model only if it passes **both**:

- `context.DEFAULT_MODE_TOOL_NAMES` (`context.py:40-60`) — the per-mode allowlist, which is Gate 1 of `policy.decide`; and
- `agent.select_tools`'s `ordered.extend([...])` block (`agent.py:176-206`) — the static registration.

Phase 1 already added the principal gate (`policy.filter_tools`) in the client, so no further policy work is needed here — only the two lists above. Decision record `0007-memory-tool-visibility` (kept short; it is mostly a note to self).

## 3. Phase mapping onto the base plan

| Memory phase | Name | Depends on | Base-plan anchor |
| --- | --- | --- | --- |
| M0 | Per-session working memory ✅ | base Phase 3, §2.2/§2.3 | after Phase 3 |
| M1 | Working memory in the turn + hand-over ✅ | M0, base Phase 5 | with/after Phase 5 |
| M2 | Long-term store (`mem`) ✅ | base Phase 4, §2.1 | after Phase 4 |
| M3 | Automatic retrieval ✅ | M2, base §20 work | folds into base Phase 4/5 §20 |
| M4 | Candidate extractor + inbox ✅ | M2 | after base Phase 6 |
| M5 | Consolidation + decay ✅ | M1, M4 | after M4 |
| M6 | Skill connection ✅ | M3, M5 | after M5 |
| M7 | Intents + observability | M3 | last |

Rule unchanged: do not start M(N+1) until M(N)'s acceptance scenarios pass. M0/M1 can run in parallel with base Phase 4/5 work (different files), but M2 must not start before base Phase 4's `archive.db` exists, because `mem_sources.turn_id` points into it.

## 4. Schemas (grounded)

### 4.1 `mem` — per principal, inside `archive.db`

> **Superseded by base-plan Phase 6 (§13.4, decision `0030`).** This store is no
> longer a separate `memory.db`: the `mem` table was renamed to `facts` and now
> lives **inside** the principal's `archive.db` (`freeda_core/archive.py` owns
> the schema). The columns below are unchanged; `mem_fts`→`facts_fts`,
> `mem_sources`→the shared `sources` table (`derived_kind='fact'`),
> `mem_events`→`fact_events`. A pre-existing `memory.db` is folded in once,
> idempotently, on first use.

As the tiers doc §3.3, with two adjustments: the FTS mirrors `facts` by `rowid` (matching the verified aimemory pattern so the query-rewrite in `freeda_memory.py:62` can be reused), and `tainted` is `INTEGER DEFAULT 0`. The rows below use the original `mem` name; see the note above for the shipped names.

```sql
CREATE TABLE mem (
  id TEXT PRIMARY KEY,                       -- m_xxxxxx
  kind TEXT NOT NULL,                        -- fact|preference|lesson|event|intent|project_note
  text TEXT NOT NULL,
  scope TEXT NOT NULL DEFAULT 'owner',       -- owner | all | role:<n>
  project TEXT,
  status TEXT NOT NULL DEFAULT 'active',     -- proposed|active|superseded|stale|rejected
  confidence REAL DEFAULT 0.8,
  salience REAL DEFAULT 0.5,
  created INTEGER, updated INTEGER,
  last_used INTEGER, use_count INTEGER DEFAULT 0, shown_count INTEGER DEFAULT 0,
  expires INTEGER, superseded_by TEXT,
  tainted INTEGER DEFAULT 0,
  trigger TEXT);                             -- intents: project:<path>|keyword:<w>|date:<iso>
CREATE VIRTUAL TABLE mem_fts USING fts5(text, content='mem', content_rowid='rowid');
CREATE TABLE mem_sources (mem_id TEXT, turn_id INTEGER, note TEXT);            -- provenance
CREATE TABLE mem_events  (ts INTEGER, mem_id TEXT, event TEXT, detail TEXT);   -- shown|used|edited|superseded
```

`scope` and `tainted` are applied **inside** the FTS query, exactly as the base plan requires for `archive.db` (§4.1). Per-principal DB file ⇒ a guest query cannot reach owner rows at all.

### 4.2 Working file — one per logical session

As the tiers doc §3.2: fixed sections `Goal | Decisions | Constraints | Open items | Findings | Refs`, one `[w_xxxx]` entry per line with a trailing `<!-- pinned: … source: … -->` comment. Decisions and Constraints pin by default. Legacy tool input is a single `line`, so `working_memory_add` maps to `working_add(section='Findings', text=line)` until the new API is live (alias, logged).

## 5. Module layout and integration hooks

New `freeda_core/` modules (one owner per file, standard library + sqlite only):

- `working.py` — parse/render/trim the per-session file; section + pin rules.
- `mem.py` — `mem` schema, write policy (tiers doc §5), FTS query with scope+taint inline, supersession, decay.
- `retrieve.py` — the cross-tier ranked fetch and budget fill (tiers doc §4.1 step 4).
- `extract.py` — the rule-based candidate extractor (`remember`/correction/decision/constraint signals).
- `consolidate.py` — task-end and idle passes.
- `skill_match.py` — "use when" FTS match + `skill_stats`.

Adapters at the repo root, registered the way `jira_tools.py` is (`agent.py:18` import, `select_tools:176-206` `ordered.extend`):

- `working_tools.py` — `working_add/get/update/done/clear`, `context_pin`, `context_status`.
- `memory_tier_tools.py` — `remember`, `recall`, `memory_update`, `memory_inspect`, `forget`, `memory_inbox_list/resolve`.
- extend `skill_tools.py` — `skill_suggest`, stats; keep `skill_read/add/used` unchanged.

Hooks to edit (thin edits, all verified):

| Hook | File:line | Change |
| --- | --- | --- |
| Per-mode allowlist (Gate 1) | `context.py:40-60` `DEFAULT_MODE_TOOL_NAMES` | Add the new tool names to `chat`/`plan` (+ `work` inherits all) |
| Tool registration | `agent.py:176-206` `ordered.extend([...])` | Append the new tools; dedupe block `:208-217` already handles collisions |
| Working-memory entry | `identity_tools.py:57-61` `begin_session`, `:457-524` tools | Replace with per-session file under `paths.principal_root()`; keep `working_memory_*` as aliases |
| Turn entry (principal + retrieval) | `assistant.py:249→:265→:284` | Resolve principal (done in Phase 1); run pre-turn retrieval here, append blocks to the user input |
| Client turn body | `local_qwen_client.py:~2950` `_guarded_body`, `:2167-2176` | Principal already set; the policy filter already runs — no change for M0 |
| Code mode | `code_backend.py:536` `handoff(max_chars=6000)` | Inject the retrieval + working block beside the hand-off, before `opencode run` |
| Long-term aliases | `freeda_memory.py:211,246` | `memory_search`→`recall(tiers=['long'])`, `memory_add`→`remember(kind='fact')`; keep the MCP client for the one-release migration |
| Skill surface | `skill_tools.py:293-319` `prompt_block`, `:443/462` `promote/demote` | Prompt index unchanged; expose `promote`/`demote` through the existing approval broker for `skill_suggest` demotion proposals |
| Session index (episode pointer) | `freeda_sessions.py:197/208` `set_title`/`set_context` | Store the working-file pointer / active segment for hand-over (base plan §4.2) |

Budgets and switches come from the env table in the tiers doc §8 (`FREEDA_MEMORY_BUDGET=0.08`, `FREEDA_WORKING_BUDGET=0.06`, `FREEDA_RECALL_MS=200`, `FREEDA_DECAY_DAYS=180`, `FREEDA_AUTOREMEMBER=owner_explicit`, `FREEDA_MEMORY=on`) — read through `freeda_core/paths.py`, never `os.environ` scattered.

## 6. Phase task lists, acceptance and tests

Test convention is unchanged (C11): pytest + `tests/`, every test uses the `freeda_home` fixture, no network, never touches the real home. Acceptance for each phase is the set of tiers-doc §11 scenarios tagged with it, plus the metric rows in §12 that apply.

**M0 — per-session working memory. ✅ DONE.** `freeda_core/working.py` + `working_tools.py`; file at `paths.principal_root(pid)/working/<sid>.md`; sections + `[w_xxxx]` entries + `<!-- pinned/source -->`; parse/render/trim (pinned never trimmed); `working_add/get/update/done/clear`; legacy `working_memory_*` aliases that log and map; one-time import of the old `freeda_working.md`; add names to `context.py` and `agent.select_tools`.
Accept: **W1** (notebook has Goal/Decisions/Open items, status matches the file), **W3** (session B does not inherit A; A intact on return). Plus: a value over budget trims non-pinned oldest-first and never drops a pinned entry; legacy aliases produce identical stored content. Tests: `test_working.py`, `test_working_aliases.py` (18 passed). Verified: `pytest` 158 passed (was 140); harnesses `FAILURES: none`; `eval_recall.py` 11/11; phase4 live smoke 8/8. Decisions `0011`–`0013`.

**M1 — working memory in the turn + hand-over. ✅ DONE.** `working.render_block` (priority order; pinned never dropped; cap via `FREEDA_WORKING_BLOCK_CHARS`, default 2400) and `working.turn_block` (renders only when the notebook changed or the segment is new — in-process `_INJECTED` marker); `working.handover_contributions` merged into `compaction.compact_now` (owner Goal outranks the summariser's; pinned Decisions/Constraints verbatim; open items as open items); `note_context` now tracks `last_percent`/`last_delta`; `context_pin` and `context_status` tools (usage % from `context_utils.context_info`, threshold/target from `compaction.threshold()/target()`, active segment, tail size, turns-to-compaction estimate). Both created tools added to the two visibility gates in `chat` and `plan` (chat 40, plan 44). Chat/plan injection lives in `_apply_turn_blocks` (hand-over prepended, working block appended); code mode adds the block to `_run_opencode.build_prompt`. Decision `0014`.
Accept: **S2** (pinned constraint survives three compactions verbatim, `working_get` shows it pinned), **S3** (trim order: old tool outputs first; summary/pointer with offer to re-read — base Phase 5, re-verified), **S4** (`context_status` returns real numbers), **W2** (new segment's first turn already knows Goal/Decisions), **W4** (correction supersedes; both values not active — the notebook half is M1, the supersession-link half is M4). Tests: `test_working_handover.py` (12), first half of `test_continuity.py`.
Verified: `pytest` 170 passed (was 158); harnesses `FAILURES: none`; `eval_recall.py` 11/11; phase4 live smoke 8/8.

**M2 — long-term store. ✅ DONE.** `freeda_core/mem.py` (`memory.db` per principal: schema per §4.1, FTS5 mirror with `ai`/`ad`/`au` triggers, `mem_sources`, `mem_events`); write policy §5 (`remember`: owner-explicit + untainted ⇒ active, else proposed; tainted flagged; text redacted on the way in); `search` with scope+taint inline and a `match × recency × usefulness × status` score; `get`, `update`, `supersede`, `inspect`, `note_shown`/`note_used`, `forget` (preview → confirm → delete); `kinds_summary`; idempotent `migrate_aimemory` (tag→kind, `mem_events` marker, provenance source). `memory_tier_tools.py`: `remember`, `recall`, `memory_update`, `memory_inspect`, `forget`; `freeda_memory.py`'s `memory_add`/`memory_search` are now logged aliases delegating to the store (MCP client kept for the migration path). All five registered in both gates for `chat` and `plan` (chat 45, plan 49). Decision `0015`. **Superseded in part by base-plan Phase 6 (§13.4, decision `0030`): the store moved into `archive.db` as `facts`; see §4.1.**
Accept: **L1** (owner-explicit preference stored active, recalled next session, one-line confirm), **L2** (fact by natural question with pointer), **L5** ("what do you know about X" grouped, active only), **L7**/**X2** shared with base Phase 4 redaction (nothing sensitive in `mem`/`mem_fts`). Tests: `test_mem.py` (15), `test_mem_migration.py` (6).
Verified: `pytest` 191 passed (was 170); harnesses `FAILURES: none`; `eval_recall.py` 11/11; phase4 live smoke 8/8.

**M3 — automatic retrieval. ✅ DONE.** `freeda_core/retrieve.py`: `candidates()` gathers long-term (`mem.search`), intents (all active, trigger-gated on project/keyword/date), episodes (summaries first) and skills ("use when" overlap), each tagged with a tier weight; ranks with one score `match × recency × usefulness × tier weight`. `for_turn()` fills the budget (`FREEDA_MEMORY_BUDGET`, 200 ms ceiling, 320-char per-item cap), marks tainted items, counts injected long-term items as shown, and returns `""` on any failure. `recall.retrieve_for_turn` is now a thin delegate, so the chat and code (`_run_opencode.build_prompt`) call sites are unchanged. `mem._match_expr` returns `None` for unmatchable queries (no FTS5 syntax errors). `FREEDA_MEMORY=off` is the kill switch. Decision `0016`.
Accept: **E1** (decision three sessions ago, with session/segment/turn pointer), **E2** (auto-widen to another project, note the source), **X4** (8,192-window model: blocks shrink to ~650 tokens, pinned still fit, turn not blocked). Metrics: p95 latency < 200 ms (measured 8 ms); zero over-budget blocks; trivial input returns nothing. Tests: `test_retrieve.py` (14), second half of `test_continuity.py`; harness `scripts/eval_memory.py` (19 checks).
Verified: `pytest` 205 passed (was 191); harnesses `FAILURES: none`; `eval_recall.py` 11/11; `eval_memory.py` 19/19; phase4 live smoke 8/8.

**M4 — candidate extractor + inbox. ✅ DONE.** `freeda_core/extract.py`: `detect(text)` (explicit remember, always/never, corrections, decisions, constraints, "my X is Y"), `from_turn(principal, *, user_text, session, tainted, recalled, turn_id)` (explicit+untainted ⇒ active; inferred/tainted ⇒ proposed + flagged; decisions → working Decisions, constraints → working Constraints; correction commits new active + supersedes recalled; conflict detection supersedes older same-kind item), plus supersede-target storage in `mem_sources.note` (`supersedes:<id>`). `mem` helpers: `proposed`, `pending_supersede`, `accept`, `reject`. `memory_tier_tools.py`: `memory_inbox_list`, `memory_inbox_resolve`. `local_qwen_client.py`: post-turn hook `_extract_after_turn` (reads only owner's raw words before blocks appended; tainted flag from `memory_file_tools._tainted()`); `retrieve.last_shown` links correction to the injected item. Policy `tainted=True` now blocks every tool on a tainted turn. Decision `0017`. Accept: **L3** (supersede not delete; answers new and "was X before"), **L4** (inferred ⇒ proposal, not active), **L8** (owner-scope never returns to a friend principal), **X1** (injection creates no memory/skill; any proposal flagged tainted), **X3** (newest owner statement wins, older superseded, one line said). Tests: `test_extract.py` (16), `test_inbox.py` (6), extend `test_policy.py` (taint). Verified: `pytest` 228 passed (was 205); harnesses `FAILURES: none`; `eval_recall.py` 11/11; `eval_memory.py` 24/24; phase4 live smoke 8/8.

**M5 — consolidation + decay. ✅ DONE.** `freeda_core/consolidate.py`: `consolidate()` promotes pinned Decisions/Constraints, done Open items (as findings) and Findings/Refs; a near-duplicate bumps the existing item's salience and adds a `consolidated:` source, anything else becomes a **proposed** item (never a silent active write); it writes one `event` memory with a `segment:<file>` pointer and archives + clears the working file. `decay()` decays salience for items unused 180 days, marks low-salience unused items `stale`, expires past-dated intents, and counts near-duplicate pairs (the owner-gated merge is deferred; `dry_run` writes nothing). Correction-supersession stays in M4's extractor, which sees the owner's turn. `WorkingDoneTool` runs consolidation best-effort and lists the proposals once. CLI: `consolidate --session`, `decay`, `dry-run`. Decision `0018`.
Accept: **W5** (`working_done` shows one summary, batches proposals once, writes one event with a pointer, archives + clears; no silent long-term writes, no per-item nagging). Tests: `test_consolidate.py` (9).
Verified: `pytest` 237 passed (was 228); harnesses `FAILURES: none`; `eval_recall.py` 11/11; `eval_memory.py` 27/27; phase4 live smoke 8/8.

**M6 — skill connection. ✅ DONE.** `freeda_core/skill_match.py`: `match(query, limit=2)` / `lines(query)` add at most two `[Skill match: <id>, use when: ...]` lines (the always-loaded index is unchanged); `stats()` / `uses()` read `skill_tools.HISTORY` back into uses, successes, failures, partials and last-used; `failure_proposal(id)` proposes a revision after two consecutive failures (the active recipe is never edited) and `proposals()` lists them; `repeated_procedures(principal, min_repeats=3)` recovers ordered tool calls from the archive, keeps runs that recur in three or more sessions, drops runs contained in a longer one, and returns candidates with episode pointers; `suggest(task)` combines matches, matching drafts and candidates. `archive.py` gains `tool_calls(principal)`. `retrieve.candidates` delegates skill matching to `skill_match.match`, keeping one ranking and the two-line cap. `skill_connection_tools.py`: `skill_suggest`, `skill_stats` (read-only; registered in `select_tools` and both gates). `consolidate.consolidate` returns `skill_candidates`; `WorkingDoneTool` lists them once. `isolated_transcripts` also redirects `skill_tools.HISTORY`. Decision `0019`.
Accept: **P1** (candidate from three sessions, evidence pointers, approval card, not auto-active), **P2** (match line present, follows recipe, records outcome), **P3** (two same-reason failures ⇒ revise proposal, no silent edit), **P4** (project-only skill not offered elsewhere). Tests: `test_skill_match.py` (7), `test_skill_stats.py` (8).
Verified: `pytest` 261 passed; `eval_memory.py` 27/27; `eval_recall.py` 11/11; phase4 live smoke 8/8; root harnesses `FAILURES: none`.

**M7 — intents + observability. ✅ DONE.** `freeda_core/mem.py`: `fire_intent(principal, id, keep=None)` bumps use/last-used, records a `fired` event and sets `status='done'` unless `repeat` (or `keep=True`); the store gains an idempotent `repeat` column (`_migrate`) and `done` in `STATUSES`; `_why(item, query)` gives every search hit a short reason; `remember`/`inspect`/`accept`/`reject`/`fire_intent` write audit events with ids and flags only. `freeda_core/retrieve.py`: intent candidates carry `trigger`/`repeat`/`why`, and `for_turn` fires exactly the intents it injected *after* the block is built, so one-shot intents retire once and never repeat. `freeda_core/recall.py`: `session_recall` stamps `why` on summary and turn results. `memory_tier_tools.py`: `RememberTool` gains `repeat`; `RecallTool` prints `[why: ...]`; `MemoryInspectTool` shows added/last-used dates, use/shown counts, the intent trigger/repeat, superseded-by, and each source's episode pointer and owner words. `archive.get_turn(principal, id)` reads one turn with its pointer and text. Decision `0020`.
Accept: **L6** (inspect shows item, source, owner's words, use count), **X5** (intent fires once in the right project, then `done` unless kept), **X6** (whole-chain: constraint survives two compactions, approved items answer a week later, rejected item never reappears, episode pointer offered, matching skill offered). Tests: `test_intents.py` (6), `test_observability.py` (10), `eval_memory.py` (35 checks).
Verified: `pytest` 277 passed (was 261); `eval_memory.py` 35/35; `eval_recall.py` 11/11; phase4 live smoke 8/8; root harnesses `FAILURES: none`.

## 7. Open decisions — defaults

| # | Decision | Default | Note |
| --- | --- | --- | --- |
| 1 | aimemory as primary | **No** — build `mem`, aimemory alias for one release | Resolved by §2.1 |
| 2 | Working-file location | `paths.principal_root(pid)/working/<sid>.md` | §2.2 |
| 3 | Legacy working file | Import once into the active session, then leave | §2.2 |
| 4 | Working sections | Goal, Decisions, Constraints, Open items, Findings, Refs | tiers doc §13; a format constant |
| 5 | Long-term write default | owner-explicit only; inferred ⇒ inbox | tiers doc §8 |
| 6 | Budgets | memory 8 %, working 6 %, recall 200 ms, decay 180 d | env-overridable |
| 7 | `scope='auto'` widening | fixed FTS score floor; config value | tune with `eval_memory.py` |
| 8 | OpenCode recall | injection only for now | matches base plan §1.3 |
| 9 | Episode pointer format | `<sid>#seg<N>#<from>-<to>` | frozen; round-trip test |

## 8. Risks and mitigations

Consolidated with the base plan's §8; new/emory-specific rows only:

| Risk | Mitigation |
| --- | --- |
| aimemory rows lose meaning on migration | migrate as `kind='fact'`, `status='active'`, copy tags; keep the alias so old callers still resolve |
| Working alias and new API drift | aliases call the same `working.py` writer; a test asserts identical stored content |
| Retrieval injects noise | hard budget + usefulness ranking + kill switch `FREEDA_MEMORY=0`; drop shown-but-never-used items |
| Rule extractor over-triggers | start owner-explicit only; log candidates; tune from inbox accept rate |
| Working file over budget | trim order with pinned never trimmed; warn when pinned alone exceeds budget |
| Memory used as an injection channel | taint rules, no commit from tainted turns, "data not instructions" framing, second-principal test |
| Cross-tier pointer drift | freeze the pointer format; round-trip producer/consumer test |
| Embeddings later | the `recall` interface does not change; add a vector column behind it |

## 9. Immediate next steps

1. Get this plan reviewed; confirm the §2 decisions before writing code.
2. Write `docs/decisions/0005-aimemory-metadata.md`, `0006-working-memory-location.md`, `0007-memory-tool-visibility.md`.
3. Finish base-plan **Phase 2** (markdown split) and **Phase 3** (session model); M0 depends on Phase 3.
4. Build **M0** (`freeda_core/working.py` + `working_tools.py` + aliases + the two visibility lists) with `test_working.py` and `test_working_aliases.py`, satisfying W1 and W3. ✅ DONE.
5. Build **M1** (working block in the turn + hand-over merge; `context_pin`/`context_status`) with `test_working_handover.py`, satisfying S2/S4/W2. ✅ DONE.
6. Build **M2** (`freeda_core/mem.py` + `memory_tier_tools.py`) with `test_mem.py` and `test_mem_migration.py`; next after M1. ✅ DONE.
7. Build **M3** (`freeda_core/retrieve.py`: cross-tier ranked fetch + budget fill) with `test_retrieve.py` and the second half of `test_continuity.py`; next after M2. ✅ DONE.
8. Keep `eval_memory.py` beside `eval_recall.py`; wire the planted-fact test into CI as the tiers doc §12 asks. ✅ `scripts/eval_memory.py` added (19 checks).
9. Build **M4** (candidate extractor + inbox): `freeda_core/extract.py`, `memory_inbox_list/resolve`, supersession on correction. ✅ DONE.
10. Build **M5** (consolidation + decay): `freeda_core/consolidate.py`, the `working_done` flow and the idle decay pass, satisfying W5. Tests `test_consolidate.py` (9). ✅ DONE.
11. Build **M6** (skill connection): `freeda_core/skill_match.py`, `skill_suggest`, repeated-procedure detection, `skill_stats`, the two-line match cap. Tests `test_skill_match.py` (7), `test_skill_stats.py` (8). ✅ DONE.
12. Build **M7** (intents + observability): intent triggers, `memory_inspect` explanations, recall "why matched", audit records. Tests `test_intents.py` (6), `test_observability.py` (10), `eval_memory.py` (35 checks). ✅ DONE.
