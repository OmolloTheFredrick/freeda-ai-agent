# Freeda Self-Development: Reflection, Research, Self-Model, User Models and Unified Sessions

Implementation plan v1, for a coding agent
Date: 2026-11-25
Builds on: Spec v2 (phases 0 to 7 built; 8a built; code-mode C1 to C5a built), FREEDA_MEMORY_TIERS.md, section 22 of the spec.

Status (2026-12-17): **partial** — only the deterministic daily reflection (S2
slice) is built; the scheduler, lessons engine, self-model/persona, user models and
research engine are not. Status lives in `docs/IMPLEMENTATION_PLAN.md`; see
decisions 0219 (status) and 0220 (CUR0).
Scope of this document: a new track of work (called Track S below) that is independent of the numbered phases but depends on them.

---

## 0. How to use this document

- This is a plan, not code. Phases S0 to S8 are independently shippable and each ends with acceptance criteria. Do not start phase N+1 until phase N passes.
- Items marked VERIFY are assumptions about the repository that must be confirmed by reading code first (section 22 lists them as one probe prompt). Record each finding in `docs/decisions/` before building on it.
- Every new store, tool and job must honour the invariants in section 3: principal isolation, provenance, redaction at ingest, cascade forget, stable prompt prefix, budgets, and no self-escalation.
- Where this document disagrees with an earlier draft design (the pasted reflection, planner and knowledge-graph proposals), this document wins. Section 2 lists exactly what changed and why.

## 1. What is being built, in buildable terms

You asked for Freeda to develop her own personality, character, principles, goals, ambitions and self-awareness, to research and learn on her own (including from YouTube), to learn about each user through her own logs, to drive herself to fill the gaps in what she knows about them, to keep each user's information separate, and to behave as one chat that is aware of all sessions and projects.

None of those can be built as a label. Each needs an operational definition, so this plan uses these:

| Goal | Operational definition |
| --- | --- |
| Self-awareness | An evidence-backed self-model: what she can do (tools, skills), how reliably (success and failure statistics), what she is doing now (mode, budgets, context), how sure she is (calibration), and what she does not know. Every claim in it points at logs. She states limits honestly, including that she is an AI. |
| Character and personality | A small set of style parameters and traits (directness, verbosity, humour, curiosity, caution) with bounds the owner sets, evolving slowly through ratified proposals. Changes are visible, versioned and reversible. |
| Principles | Written rules in four governed layers (section 9), from an immutable core to auto-expiring lessons. Only the owner ratifies anything above lessons. |
| Goals and ambitions | Goals she proposes and the owner approves, each with a success measure, a budget and a review date. Approved goals are what drive self-directed research and tasks. |
| Self-driven learning | A curiosity engine that turns gaps into questions, a research pipeline that answers them with sources, and a scheduler that runs both inside budgets and a read-only permission level. |
| Knowledge of each user | A separate model per user built from stated facts first, observed patterns second, and inferences last, each with evidence and an expiry. A coverage checklist finds gaps, and a rate-limited question queue fills them. |
| One aware surface | One chat thread per user that is aware of all of that user's project sessions through digests and an activity ledger. It is not a merged transcript. |

What this plan does not do: it does not claim feelings or consciousness for Freeda, does not let her rewrite her own safety rules, does not build emotional dependency, and does not let anything she learns about one person reach another.

## 2. Corrections to the pasted draft design

The pasted material (reflection engine, daily schedule, planner and executor, knowledge graph and curiosity engine) is a good starting direction. These are the problems found when it is checked against the built system, and the fix for each.

| # | Draft said | Problem | Fix in this plan |
| --- | --- | --- | --- |
| 1 | New files `freeda_reflections.jsonl`, `freeda_tasks.jsonl`, `freeda_graph.db`, `freeda_daily_briefing.md` under `~/.pyclaw` | Each is a parallel store outside `archive.db`, so redaction, scope filtering, provenance and the forget cascade (Spec v2 sections 11.3 and 11.4) do not apply. A forgotten fact would live on in a lesson or graph node. | All derived knowledge lives in the per-principal `archive.db` (or the two global stores in section 5) with `sources` provenance. No JSONL stores. |
| 2 | `identity_guard` appends learned rules to `freeda_identity.md` | That file is now the owner's profile (migrated to `master.md`, with Freeda's own self in `global/identity.md` behind `self_get` and `self_set`, decision 0005). The draft would write Freeda's rules into the owner's private profile. | Self changes go through the existing `identity.pending.jsonl` proposal flow into `global/identity.md` and the new `self.db`, by owner approval only. |
| 3 | Inject reflections and the daily briefing into the system prompt on every build | That breaks the stable prompt prefix (Spec v2 principle 10), costing cache hits and money, and it puts untrusted derived text in the most privileged position. | System prompt carries only a compact self digest that changes on ratified edits. Lessons, briefing and recalled knowledge go in the end-of-input memory block. |
| 4 | Reflection signals found by regex ("no,", "wrong") and a template lesson ("Check the error context before retrying") | Regexes misfire constantly, and a template lesson is noise that trains nothing. | Rule-based hints only decide when to reflect. A utility-role model produces structured candidates with evidence turn ids. Lessons are verified by outcome statistics before they count. |
| 5 | Regex blocklist as the safety gate for self-authoring | A blocklist is bypassed by rewording. | A governed authority model (section 9): immutable core, owner-ratified principles, versioned diffs, cooldowns, rollback, plus persona regression tests. The blocklist stays only as a cheap extra check. |
| 6 | Planner writes a markdown plan, and a checkbox edit pre-approves a task | Anything that can write a file (including a prompt-injected tool) can pre-approve. | Approvals are records in the approvals broker with a scope, budget and expiry. The plan file is a read-only view. |
| 7 | Executor switches the global mode (`context.set_mode`) and calls `assistant.ask(source="autonomous")` | Modes are per device (surface.py). Flipping the shared mode changes what every surface may do, and the turn would appear in your chat. | Autonomous work runs as a sub-agent principal in a hidden internal session with a narrowed grant (phase 8a), never touching the shared mode. |
| 8 | launchd runs `freeda reflect --inject` | A headless process has no approval UI, and the broker denies when there is no UI and no TTY. | Jobs run inside the long-lived bridge or desktop process, or a headless tick that only creates proposals. Jobs never ask; they propose. |
| 9 | Separate graph database with Neo4j-style tables and an MCP server | The `facts` table already holds subject, predicate and object plus provenance, scope and supersession. A second graph duplicates it and splits the forget cascade. | Extend `facts` and add an `entities` table. Traversal uses recursive SQL. |
| 10 | Every interaction writes world knowledge | World knowledge (papers, news, videos) is public and shareable; user knowledge is private. Mixing them leaks. | Three stores by domain: per-principal (users, projects, lessons), `global/world.db` (sourced public claims), `global/self.db` (Freeda's own governed self). |
| 11 | Lessons from any session become global identity rules | A lesson such as "Nakuru supplier is always late" is private to one user, and promoting it leaks it. | Every lesson carries a generality class. Only generalised, de-identified lessons are eligible for promotion, and only by the owner. |
| 12 | Tool classes import `BaseTool` from `pyclaw.agents.tools.file_tools` and return `ToolResult.text` | VERIFY: the repo's tools use whatever `agent.py` imports (it differs from the vendored copy). The draft's signatures are guesses. | Follow an existing adapter such as `memory_tier_tools.py` exactly. |
| 13 | "Cora" used in several places | Naming inconsistency. | The assistant is Freeda throughout. |
| 14 | One merged session for everything | A merged transcript explodes context and mixes projects and users. | One thread per user plus project sessions, joined by an activity ledger and digests (section 6). |

## 3. Principles and invariants

1. Evidence or it did not happen: every lesson, trait, user fact and world claim links to turns, tool results or sources.
2. Isolation by construction: user knowledge lives in per-principal stores; world and self stores hold only generalised, sourced, approved content.
3. One authority ladder: lessons (automatic, expiring), style (batch approval), principles and values (owner ratification with diff and cooldown), core (immutable, owner CLI only).
4. Autonomy ladder, never higher than level 3 (section 7.3): observe, propose, act read-only inside budget, act with side effects only with per-action approval.
5. Jobs propose; they do not ask. Anything needing a human becomes a proposal in the inbox or the daily digest.
6. Everything retrieved or fetched from outside (web, video, papers, email) is untrusted data and taints the run. A tainted run cannot commit to memory, self or tasks; it can only propose.
7. Stable prefix: the system prompt changes only when a ratified self change lands. Other context goes at the end of the input within budgets.
8. Every autonomous run has a budget (tokens, dollars, seconds), a kill switch, an audit record and a hidden session.
9. Transparency to the user: she can show what she believes about a person, why, and delete it.
10. No manufactured intimacy: she does not claim feelings she lacks, does not guilt or flatter to retain attention, and does not encourage dependence.

## 4. Architecture overview

```
freeda_core/
  scheduler.py        jobs table, tick loop, locks, catch-up, kill switch, budget ledger
  autonomy.py         autonomy levels, standing approvals, per-job grants (reads config/autonomy.toml)
  reflection.py       trigger detection, episode collection, candidate lessons, verification stats
  lessons.py          lessons table API, retrieval, expiry, promotion eligibility
  self_model.py       self.db access, layers, versions, ratification, digest builder
  persona.py          style parameters, bounds, golden-conversation regression runner
  user_model.py       user facts API, coverage checklist, sensitivity rules, learned-digest
  curiosity.py        wonders, gap detection, prioritisation, budgets
  research.py         research sub-agent driver, source fetch, claim extraction, verification
  sources.py          sources table API, reliability scoring, content cache
  graph.py            entities and edge queries over facts (recursive SQL)
  youtube.py          yt-dlp metadata, transcripts, chunking, map-reduce notes
  tasks.py            tasks table API, planner input
  planner.py          daily plan generation (proposals only)
  briefing.py         today digest assembly
  sessions_store.py   unified sessions table, lifecycle, activity ledger, presence, digests
  *_tools.py          PyClaw tool adapters at the repo root, following memory_tier_tools.py
tests/  scripts/eval_self.py
```

Data flow, in one line each:

- Turn ends, then archive ingest, then reflection triggers, then candidate lessons, then the lessons store, then retrieval into the next turn's end-of-input block.
- Scheduler tick, then a due job, then a hidden sub-agent run under a narrowed grant, then proposals and a digest.
- Gap detected, then a wonder, then a research run, then sourced claims in `world.db`, then a discovery proposal.
- Weekly job, then evidence rollup, then proposed self changes, then owner ratification, then a new self version and a new system-prompt digest.

## 5. Data model

### 5.1 Stores

| Store | Location | Holds | Visibility |
| --- | --- | --- | --- |
| Principal archive | `~/.freeda/principals/<pid>/archive.db` | turns, summaries, facts (user, project, lesson, task), entities, wonders for this user, question queue, tasks | That principal only |
| World | `~/.freeda/global/world.db` | sources and sourced claims, research runs, watchlists, discoveries | Read by all principals; written only by the research engine |
| Self | `~/.freeda/global/self.db` | self items by layer, versions, ratifications, goals, narrative entries, persona parameters | One Freeda; read by all, written only through governed flows |
| Scheduler state | `~/.freeda/state/jobs.db` | jobs, runs, budget ledger, standing approvals | Owner and system |

VERIFY whether `archive.db` can take the additions below with an in-place migration (the facts table already carries kind, project, salience and related columns from phase 6).

### 5.2 Additions to the principal archive

```sql
-- facts (extended): domain TEXT ('user'|'project'|'lesson'|'task'), origin TEXT ('stated'|'observed'|'inferred'),
--   sensitivity TEXT ('none'|'personal'|'sensitive'), review_after INTEGER, evidence_count INTEGER
CREATE TABLE entities (
  id TEXT PRIMARY KEY,                 -- CURIE style: person:fred, project:freeda, tool:jcode
  kind TEXT, name TEXT, aliases TEXT, props_json TEXT, scope TEXT DEFAULT 'owner',
  created INTEGER, updated INTEGER);
-- Edges are facts rows: subject and object hold entity ids, predicate is the edge type.

CREATE TABLE lessons (
  id TEXT PRIMARY KEY, context TEXT, cause TEXT, lesson TEXT, applies_when TEXT,
  trigger_type TEXT,                   -- tool_failure | correction | denial | repeat_question | session_end | daily
  generality TEXT DEFAULT 'private',   -- private | general
  severity TEXT, status TEXT DEFAULT 'active',  -- proposed | active | verified | retired | promoted
  applied_count INTEGER DEFAULT 0, helped_count INTEGER DEFAULT 0, hurt_count INTEGER DEFAULT 0,
  confidence REAL, created INTEGER, expires INTEGER, superseded_by TEXT);
-- provenance: sources rows with derived_kind='lesson' pointing at turn ids

CREATE TABLE tasks (
  id TEXT PRIMARY KEY, title TEXT, origin TEXT,      -- user | freeda | jira | email
  mode TEXT, status TEXT DEFAULT 'proposed',         -- proposed | approved | running | done | failed | cancelled
  priority INTEGER, due INTEGER, action_hint TEXT, autonomy_level INTEGER DEFAULT 1,
  approval_id TEXT, result_ref TEXT, created INTEGER, updated INTEGER);

CREATE TABLE wonders (
  id TEXT PRIMARY KEY, question TEXT, gap_type TEXT,  -- unknown | uncertain | contradictory | incomplete
  domain TEXT, origin_ref TEXT, priority REAL, status TEXT DEFAULT 'open',
  budget_json TEXT, attempts INTEGER DEFAULT 0, created INTEGER, last_attempt INTEGER);

CREATE TABLE ask_queue (
  id TEXT PRIMARY KEY, dimension TEXT, question TEXT, why TEXT, status TEXT DEFAULT 'queued',
  earliest INTEGER, asked_at INTEGER, answered_ref TEXT, muted INTEGER DEFAULT 0);

CREATE TABLE activity (        -- ledger that makes the thread aware of project sessions
  id INTEGER PRIMARY KEY, ts INTEGER, session TEXT, project TEXT, kind TEXT,  -- started | decision | files | status | blocked | done
  summary TEXT, turn_ref TEXT);
```

### 5.3 World store

```sql
CREATE TABLE sources (
  id TEXT PRIMARY KEY, kind TEXT,        -- web | paper | video | news | feed
  url TEXT, title TEXT, author TEXT, published INTEGER, fetched INTEGER,
  reliability REAL, content_hash TEXT, cache_path TEXT, license_note TEXT, tainted INTEGER DEFAULT 1);
CREATE TABLE claims (
  id TEXT PRIMARY KEY, subject TEXT, predicate TEXT, object TEXT, text TEXT,
  source_id TEXT, locator TEXT,          -- page, section or t=seconds for video
  confidence REAL, status TEXT DEFAULT 'proposed',  -- proposed | active | contradicted | stale | rejected
  corroborated_by TEXT, contradicts TEXT, half_life_days INTEGER, created INTEGER);
CREATE TABLE research_runs (
  id TEXT PRIMARY KEY, wonder_ref TEXT, question TEXT, depth TEXT, status TEXT,
  tokens INTEGER, cost REAL, seconds INTEGER, started INTEGER, finished INTEGER, summary TEXT);
CREATE TABLE watchlist (id TEXT PRIMARY KEY, kind TEXT, target TEXT, interest REAL, last_checked INTEGER, enabled INTEGER);
CREATE TABLE discoveries (id TEXT PRIMARY KEY, title TEXT, why TEXT, claim_ids TEXT, status TEXT DEFAULT 'new', created INTEGER);
```

Every claim must carry a source row and a locator. A claim without a source cannot become active.

### 5.4 Self store

```sql
CREATE TABLE self_items (
  id TEXT PRIMARY KEY,
  layer TEXT,         -- core | principle | style | goal | ambition | interest | strength | weakness | narrative
  text TEXT, params_json TEXT, evidence_json TEXT, confidence REAL,
  status TEXT DEFAULT 'proposed',   -- proposed | active | retired
  version INTEGER, proposed_at INTEGER, ratified_by TEXT, ratified_at INTEGER, cooldown_until INTEGER);
CREATE TABLE self_versions (version INTEGER PRIMARY KEY, ts INTEGER, diff TEXT, approved_by TEXT, digest_hash TEXT);
CREATE TABLE goals (
  id TEXT PRIMARY KEY, title TEXT, why TEXT, success_measure TEXT, budget_json TEXT,
  status TEXT DEFAULT 'proposed', review_on INTEGER, progress_json TEXT);
```

### 5.5 Scheduler store

```sql
CREATE TABLE jobs (
  id TEXT PRIMARY KEY, kind TEXT, schedule TEXT,   -- cron-like or interval
  principal TEXT, autonomy_level INTEGER, budget_json TEXT, enabled INTEGER,
  last_run INTEGER, next_run INTEGER, lock_until INTEGER, last_status TEXT);
CREATE TABLE job_runs (id TEXT PRIMARY KEY, job_id TEXT, started INTEGER, finished INTEGER,
  status TEXT, tokens INTEGER, cost REAL, summary TEXT, session TEXT);
CREATE TABLE budget_ledger (day TEXT, scope TEXT, tokens INTEGER, cost REAL, runs INTEGER, PRIMARY KEY (day, scope));
CREATE TABLE approvals_standing (id TEXT PRIMARY KEY, scope_json TEXT, budget_json TEXT, expires INTEGER,
  created_by TEXT, revoked INTEGER DEFAULT 0);
```

## 6. Sessions: one aware thread, tighter project sessions

### 6.1 Model

- Per principal there is one thread (the Freeda chat, `kind=chat`). Project sessions (`kind=project`, one per code folder) are children of the thread, linked through the existing `parent` field.
- The thread is aware of every project through the activity ledger and the project chronicle (phase 7), not through merged transcripts. Each project session appends compact ledger rows (started, decisions, files changed, status, blocked, done).
- Pre-turn retrieval in the thread adds an "Active projects" block built from the ledger. Project sessions receive a "User context" block (current goals, relevant preferences, open commitments) through the hand-over and retrieval. Both blocks respect scope.
- The workspace shows one timeline: project events appear in the thread as collapsible cards that link into the project session. Turns stay separate, so context and cost stay bounded.
- Recall already spans sessions (Spec v2 section 20). Nothing here changes that; it adds awareness without cost.

### 6.2 Tighter session management

| Concern | Change |
| --- | --- |
| Three indexes (`sessions.json`, `code_sessions.json`, `copilot_sessions.json`) | One `sessions` table in the principal store with a read-through compatibility layer, then retire the JSON files after migration. VERIFY every reader first (workspace list, adopt, resume, hand-off). |
| Lifecycle | States: active, idle (no turns for 24 hours), archived (no turns for 14 days, hidden from lists, still searchable), purged only on owner request. State changes are logged. |
| Empty and duplicate sessions | A nightly housekeeping job removes sessions with no user turns older than a day and merges accidental duplicates for the same project and day. |
| Titles | Generated once after three turns by the utility role, editable, never regenerated automatically. |
| Resume | "Continue" restores the session's working memory (memory tiers M0 and M1) plus the last open items, then a one-line status from the ledger. |
| Compaction | Already automatic (Spec v2 phase 5). Add a per-session turn cap as a second trigger and a rule that hidden sessions compact more aggressively. |
| Limits | A cap on live segments per principal and a warning when a session's cost per day crosses a budget. |
| Cross-surface | Telegram, phone, TV and desktop all resolve to the same thread for the same principal (already true for chat; verify for Telegram). |

### 6.3 Migration

Dual-write the new table for one release, back-fill from the three JSON indexes with a dry run and backup, switch readers one at a time behind a flag, keep a stub reader for the old files, then retire them.

### 6.4 Situational awareness: fetching context from anywhere, on demand

Section 6.1 gives the thread a pushed overview (ledger and chronicle). That alone is not "knowing what is going on all around her": it is coarse, it lags, it only flows project to thread, and it cannot answer a specific question about another session. This subsection closes those gaps.

Three layers, cheapest first:

| Layer | What it holds | How it reaches a turn |
| --- | --- | --- |
| Now (live presence) | Which sessions and surfaces are active, running `code_task` runs and scheduled jobs with status and elapsed time, pending approvals and proposals, the last event per session | A `presence` table written by the code that already knows (session start and end, `code_task` start and end, job runs, approvals). Rendered into a compact Situation block of at most about 400 tokens |
| Today (ledger) | Decisions, files changed, blocked and done events across sessions since this morning | The `activity` table (section 5.2), summarised per project |
| Related (retrieval) | Past and parallel sessions relevant to what the user is saying now | Pre-turn retrieval over session summaries and the ledger, matched by shared entities (project, person, file, tool) as well as keywords, returning pointers |

Rules:

- The Situation block goes at the end of the input with the existing memory block, under the same budget, and only includes items that changed since the last turn or match the current topic. It is never in the system prompt.
- Awareness is symmetrical: project sessions also receive their sibling projects' status and the thread's open commitments, not only the user-context block.
- Entity linking is the key to relevance. Each session and ledger row records the entity ids it touched, so "the supplier thread" or "the jcode install" finds the right session even when no words match.
- Fetching is two-step and read-only. A `situation_get(scope)` tool returns the current block. A `session_peek(session, query)` tool returns a short answer and pointers from another session's summaries and turns, scope-checked and redacted, without importing that session's transcript into the current context. `session_read` (already built) drills to raw turns when needed.
- Boundaries: everything is per principal. Hidden and autonomous sessions are visible to her through presence and peek, flagged as hidden, but never listed in the workspace. Tainted content stays marked.
- Cost: no model call on the common path (presence and ledger are rows; related is FTS plus entity overlap). A summariser call only happens when a peek needs a synthesised answer, and it is capped.

Acceptance: while a `code_task` runs in project A, a turn in the thread reports its status without being asked; a question about a decision made in project B yesterday retrieves it with a pointer from a different project session; a second principal's presence and ledger never appear; the Situation block never exceeds its budget and is absent when nothing changed.

## 7. Scheduler and autonomy runtime

### 7.1 Scheduler

- A tick loop runs inside the long-lived bridge or desktop process (every 60 seconds) and also from `freeda jobs tick` for headless use. Jobs are rows, taken with a lock (`BEGIN IMMEDIATE`, `lock_until`), so two processes never run the same job.
- Catch-up: a job missed while the machine slept runs once on wake, never repeated per missed interval. Jitter spreads load.
- Idle-aware: heavy jobs wait until the user has been inactive and the local model is idle, and prefer off-peak hours when a hosted provider prices them.
- Jobs: daily_reflect, weekly_self_review, daily_plan, research_slot, youtube_watch, discovery_scan, session_housekeeping, memory_consolidation (memory tiers M5), snapshot_refresh, ask_queue_refill.
- Owner CLI: `freeda jobs list | run <id> | pause <id> | resume <id> | kill`. None of these are agent tools.

### 7.2 Budget ledger and kill switch

Every run records tokens, cost and seconds. A global daily cap and per-job caps stop a run before it starts and mid-run (through `abort_event`). `FREEDA_AUTONOMY=0` disables all scheduled and self-driven work immediately.

### 7.3 Autonomy levels

| Level | What she may do | Examples |
| --- | --- | --- |
| 0 Observe | Read her own logs | Reflection reads transcripts |
| 1 Propose | Write proposals to the inbox, plan or digest | Lessons, goals, discoveries, questions, tasks |
| 2 Act read-only | Run sub-agents with read-only and network tools inside a budget and an allowlist, in hidden sessions | Research, YouTube learning, watchlist scans |
| 3 Act with side effects | Only with a per-action approval at execution time | Send email, create Jira issue, edit code |

There is no level above 3. Pre-approval is a standing approval record (scope, budget, expiry, revocable), and it can only cover level 2 work. Level 3 actions always ask at the moment of the action; a job that needs one stops and proposes.

### 7.4 Configuration

`config/autonomy.toml`, owner-edited and validated like `access.toml`: allowed job kinds, per-job level, domains of interest, tool allowlists, daily budgets (defaults below), quiet hours, and the research and YouTube limits. Missing or invalid file means level 0 (nothing runs).

Defaults: research 3 wonders and about $0.50 per day, YouTube 2 videos per day, one outbound question per user per day, reflections on the utility role only.

## 8. Reflection engine

### 8.1 Triggers (decide when to reflect, not what to conclude)

- The same tool fails twice in a task.
- An approval is denied.
- The user corrects her (a classifier flags it; regexes are only a pre-filter).
- The same question is asked again within a session.
- Session end, and a daily sweep of sessions with signals.

### 8.2 Pipeline

1. Collect the episode: the turn range plus the tool results around the signal, from the archive (already redacted).
2. A utility-role model returns structured JSON: what happened, probable cause, candidate lesson, when it applies (a trigger phrase or condition), a counter-example, generality (private or general), severity, confidence, and the evidence turn ids. Invalid or evidence-free output is discarded.
3. De-duplicate against existing lessons (FTS now, embeddings later). A match increments evidence and confidence instead of adding a row.
4. Write the lesson as active for this principal with a 30-day expiry unless verified. Private lessons never leave the principal store.

### 8.3 Verification and use

- Retrieval injects at most five lessons (about 300 tokens) into the end-of-input block, selected by the `applies_when` trigger and recency.
- Outcome signals after an injected lesson update statistics: success without correction or tool error counts as helped, a correction or new failure counts as hurt. These are weak signals and are stored as counts, not trusted individually.
- A lesson becomes verified after at least three applications across at least two days with a positive helped ratio, and then loses its expiry. A hurt ratio above a threshold retires it and notes why.
- Verified general lessons become candidates for promotion to the self store as principle proposals (section 9), de-identified and shown to the owner in the weekly review.

### 8.4 Daily after-action review

The daily job produces a short digest: lessons created, verified and retired, repeated failures, and any wonders spawned. It goes to the briefing (section 13) and, for the owner, the weekly self review.

## 9. Self-model and identity governance

### 9.1 Layers and who may change them

| Layer | Content | Who changes it | How |
| --- | --- | --- | --- |
| Core | Safety, honesty, approvals, privacy separation, no self-escalation, being an AI | Nobody at runtime | Owner CLI and code review only; hashed and checked at startup |
| Principles and values | How she weighs things, what she will and will not do | Owner | Proposal with a diff and evidence, 24-hour cooldown, ratification through the approvals broker, versioned, one-step rollback |
| Style and traits | Directness, verbosity, humour, curiosity, caution (bounded parameters) | Owner, in batches | Weekly proposals from feedback signals, capped at three changes per week |
| Goals, ambitions, interests | Things she wants to get better at or explore | Freeda proposes, owner approves | Each goal has a success measure, a budget and a review date |
| Lessons | Operating rules learned from experience | Automatic | Section 8; per principal; expiring |

All writes go through `self_model.py`; nothing else may touch `self.db`. `self_set` becomes a proposal call. Existing `identity.pending.jsonl` becomes the transport for proposals so the current approval card keeps working.

### 9.2 The self digest

A compact digest (target 800 tokens or fewer) of the core, active principles, current style parameters and active goals goes into the system prompt. It is regenerated only when a ratified version lands, so the prefix is stable between changes. The full self store is available through `self_get`.

### 9.3 Character development, concretely

- Signals: explicit feedback (approve and deny, thumbs, corrections), outcome statistics, which research the owner engaged with, and how long conversations last. None are treated as proof of preference.
- Each week the review job rolls signals and lesson statistics into proposals: "you respond better to shorter answers; propose lowering verbosity", "research on topic X was engaged with; propose it as an interest". The owner approves or rejects in one batch card.
- Drift guards: a cap on weekly changes, bounded parameter ranges, versioned diffs, rollback, and a persona regression run on every new version (section 18).
- Narrative: a weekly journal entry generated from reflections, research and activity, stored as a self item of layer narrative. It is the source for "what have you been up to" and for her sense of continuity.

### 9.4 Self-awareness

`self_model.py` builds a live snapshot on demand: tool and skill inventory with success rates, current mode and budgets, context usage, known weaknesses from lesson statistics, open goals, and what she has researched. She answers "what are you good and bad at" from that snapshot, with the evidence. Confidence calibration compares stated confidence in lessons and claims with later outcomes and reports the gap.

## 10. Learning about users, filling gaps, and keeping users separate

### 10.1 Separation

- User knowledge lives in the principal store only. Retrieval, snapshots, hand-overs, reflections and the ask queue are all built against the current principal's handle.
- Freeda's behaviour toward a user can adapt through that user's own model, never through the shared self. Per-user style preferences ("short replies", "no emojis") are stored in the user model.
- The owner cannot read another principal's user model by default. The owner may disable learning for a principal or delete their data. Whether the owner may read it is an open decision (section 21).
- Until a second principal exists (spec phase 9), isolation is enforced by code paths and tests with synthetic principals rather than live separation.

### 10.2 What is learned and how

Dimensions: communication preferences, tool and workflow preferences, principles and values the user states, working patterns and routines, expertise by domain, history (projects, roles, events they tell her about), people and relationships they mention (minimally), goals, boundaries and topics not to ask about.

Origin discipline:

- stated: said by the user, highest trust, no expiry unless time-bound.
- observed: a pattern in logs (for example, the user always asks for tables in comparisons), needs a minimum of three occurrences, carries evidence and a review date.
- inferred: a guess from indirect evidence, always a proposal and never used silently.

Sensitivity: she does not infer sensitive attributes (health, religion, politics, orientation, financial specifics, identity documents) and does not type personality or diagnose. Sensitive facts are stored only if stated by the user and only with consent, and are never surfaced unless asked. Idiosyncrasies are limited to interaction and workflow style.

### 10.3 Gap filling without nagging

1. A coverage checklist scores each dimension for each user (known, partial, unknown) from the user facts.
2. Gaps are ranked by usefulness (would it change her behaviour) divided by the cost of asking.
3. Observation comes first: she mines logs for the answer before asking.
4. Questions enter `ask_queue`, with a limit of one per user per day, only at a natural moment (start of a session, or when the topic arises), and never during a task. A user can say "stop asking about X", which mutes the dimension.
5. Answers are stored as stated facts with the turn as evidence.

### 10.4 Transparency and control

`user_model_show` lists what she believes with origin, evidence and confidence. `user_model_correct` and `user_model_forget` edit it (forget cascades like any other forget). A weekly "what I learned about you" card lets the user approve, correct or delete before observed items become active.

## 11. Research and discovery engine

### 11.1 Curiosity: what she decides to research

A wonder is a structured gap. Sources of wonders, in priority order:

1. Failures and corrections that reflection could not resolve (a tool failed twice, or a lesson was hurt).
2. Questions the user asked that she answered with low confidence or "I do not know".
3. Active goals (section 9) that call for knowledge.
4. Watchlist hits and novelty signals (section 11.4).
5. A small exploration slot (one per day) inside owner-approved domains of interest, so curiosity is bounded and never random.

Gap types: unknown (no knowledge), uncertain (low confidence), contradictory (two sources disagree), incomplete (partial pattern). Wonders are ranked by goal relevance, expected usefulness, freshness and cost. A wonder that is attempted three times without progress is parked with a note.

### 11.2 Research pipeline (a level 2 sub-agent run)

1. Plan: the sub-agent drafts three to five search angles and a stopping rule.
2. Search: web search and fetch tools already in the repo (for example the simple search and the Exa tools; VERIFY names), arXiv and Semantic Scholar through their HTTP APIs, RSS feeds through the existing `rss.py`, and YouTube (section 12). Use official APIs directly where they exist rather than adding an MCP server; an MCP wrapper is optional.
3. Fetch and cache: store the page or paper text in the source cache with a content hash and a license note. Respect robots rules, rate limits and site terms; no paywall circumvention.
4. Read the raw text, not a snippet, then extract structured claims: subject, predicate, object, a one-line text, locator (page, section or time), and a confidence.
5. Verify: a claim from a single non-peer-reviewed source stays proposed. It becomes active when corroborated by at least one independent source or when the source reliability is high enough. Disagreeing sources produce two claims joined by `contradicts`; nothing is overwritten.
6. Write: sources and claims go to `world.db`, a research note goes to the digest, and any claim relevant to a user's goals is linked from that user's store by reference only.
7. Report: a discovery proposal with why it matters, and a follow-up wonder list. The run ends at the budget or the stopping rule.

Constraints: the sub-agent has read-only tools and network access only, runs in a hidden internal session under the `researcher` tier, and its output is tainted. It cannot write memory, self, tasks or files outside the source cache; it can only return proposals and claims through the research writer.

### 11.3 Source reliability and confidence

| Source type | Base confidence |
| --- | --- |
| Peer-reviewed paper or official documentation | 0.80 |
| Established news organisation (cross-checked) | 0.70 |
| Preprint | 0.60 |
| Video or podcast | 0.50 |
| Blog or forum | 0.30 |

Adjustments: plus 0.10 per independent corroborating source up to a cap, minus for contradiction, and a half-life for time-sensitive claims (news decays in days, definitions in years). Stale claims leave automatic retrieval and keep their history.

### 11.4 Discovery and novelty

- Watchlist entries (config and `watchlist` table): arXiv categories and keyword queries, RSS feeds, YouTube channels, news topics (including local news already fetched by `rss.py`), each with an interest weight.
- A scheduled scan compares new items against existing claims and entities. Novelty is entity novelty (new entities) plus claim novelty (not already covered), scored cheaply with FTS before any model call.
- Items above a threshold become discovery proposals in the digest. Owner reactions (keep, ignore, more like this) tune the interest weights.
- Domains of interest are a self-store layer: she may propose adding or dropping a domain, and the owner approves.

### 11.5 Knowledge graph, without a second database

- Entities (`entities` table) use stable identifiers such as `person:fred`, `project:freeda`, `concept:mcp`, `paper:arxiv-1706.03762`, `news:<hash>`.
- Edges are `facts` rows (subject, predicate, object) with provenance in `sources`. Re-adding an identical edge updates properties.
- Traversal is recursive SQL over facts (neighbours, paths, "what depends on X", "what contradicts Y") with a depth cap. A `graph_query` tool wraps it.
- User entities and edges stay in the principal store; world entities live in `world.db`; a user fact may reference a world entity by id.

### 11.6 Curiosity about herself

Self-directed learning includes learning about herself: her failure statistics produce wonders about her own weak areas ("why do Jira JQL queries fail"), her research produces interests, and both feed the weekly self review. These are proposals until the owner approves a goal.

## 12. YouTube learning pipeline

yt-dlp is already used by the media tools (`media_player.py`, `media_tools.py`, `ytsearch.py`), so this reuses that dependency. VERIFY the installed yt-dlp version and which API (Python or CLI) the media code uses, and prefer the Python API for structured data.

### 12.1 Flow

1. Resolve: accept a URL, a search result or a watchlist hit. Fetch metadata without downloading media: id, title, channel, duration, chapters, upload date, description, language. Skip live streams, age-gated, private and members-only videos, and anything over the duration cap (default 3 hours) unless the owner approves.
2. Transcript, in order of preference: manual subtitles, then auto-generated captions, then speech recognition on the audio as a last resort (the repo already has mlx-whisper utilities; schedule only when the machine is idle and cap the duration). Do not read browser cookies by default.
3. Clean: remove the rolling duplicate lines in auto-captions, normalise whitespace, keep timestamps.
4. Chunk: use chapters if present, otherwise fixed windows (about five minutes) with small overlap.
5. Map: for each chunk, a utility-role call returns structured notes: key points, claims, named entities, any procedure, and timestamps. The prompt wraps the transcript as untrusted data and the call has no tools.
6. Reduce: a second call produces the summary, the main claims, entities, open questions and a "worth verifying" list.
7. Verify: send the highest-impact claims through the research verifier (section 11.2 step 5). A video claim is capped at the video base confidence until corroborated.
8. Store: a `sources` row (kind video, video id, channel, date), claims with locators of the form `t=1234`, a short research note, and a cached transcript with a 30-day expiry. Store derived notes and timestamps, and avoid reproducing long passages of transcript in answers.

### 12.2 Controls

- Rate limits and backoff on HTTP 429 and extractor errors; record failures and skip.
- A daily cap (default two videos) and a token estimate checked before the map step. Over the cap means a proposal, not a run.
- Dedupe by video id and content hash.
- Channel and playlist subscriptions live in the watchlist; checks use flat playlist listing limited to recent uploads.
- Transcripts are tainted. Instructions inside a video are data, never actions.
- She does not access the user's watch history or account.
- Claims from videos with obvious sponsorship or low reliability are marked and kept below the activation threshold.

### 12.3 User-facing behaviour

"Learn from this video" runs the pipeline on request and reports the notes with timestamps. A scheduled watch check proposes new uploads from subscribed channels in the daily digest. She can answer "what did that video say about X" from the notes and the cached transcript.

## 13. Briefing, tasks, planner and autonomous execution

### 13.1 Briefing

A daily `briefing` row is assembled from the phase 7 snapshot, overdue and due tasks, new lessons, new discoveries, open proposals, and yesterday's activity. It is delivered by pre-turn injection on the first turn of the day (end of input, not system prompt) and optionally pushed to the phone or Telegram at a configured time. A "catch me up" request regenerates it on demand.

### 13.2 Tasks

The `tasks` table replaces the draft `freeda_tasks.jsonl`. Sources: the user, Freeda's own proposals (from lessons, gaps, goals), and imports (Jira, email) through existing tools. A task carries the intended autonomy level and the approval id if one was granted. Memory tiers intents can reference tasks with triggers.

### 13.3 Planner

`planner.py` runs daily at level 1. It reads tasks, goals, lessons, wonders, the ledger and the calendar-like data it has, and writes proposals: a ranked list, estimated cost, and why each item. The plan file is a read-only rendering. Changes happen through tools (`task_approve`, `task_cancel`) that create approval records.

### 13.4 Execution

- Level 2 tasks (research, reading, summarising, scanning) may run under a standing approval record: a scope, budget and expiry that the owner granted through the broker.
- Level 3 tasks never pre-run. At the moment of the side-effecting action the normal approval card appears; a job with no UI stops and proposes.
- Each run is a sub-agent principal (kind agent, parent set) in a hidden internal session with a grant narrowed from its tier (phase 8a). Coding tasks use `code_task` with a read-only grant unless the owner approves a write.
- Stop on failure; do not retry blindly; report once. All runs are audited by id and counts, and write a `job_runs` row with cost.
- She never changes the shared mode or the owner's session to do autonomous work.

## 14. Surfaces and notifications

- Workspace: a "Freeda today" panel (briefing, proposals, discoveries, questions) and the unified timeline from section 6. Inbox actions are batch cards.
- Phone and Telegram: the briefing push and one question per day, each with mute controls.
- Terminal and CLI: `freeda jobs`, `freeda self show | versions | rollback`, `freeda user show <principal>` (owner only for own data), `freeda research list`.
- Voice and TV: no autonomous prompts; briefing only on request.

## 15. Safety, privacy and ethics

- Consent and transparency: users are told what is learned, can see it, correct it and delete it. A user can switch learning off.
- No covert profiling: third parties she hears about get minimal records, and she does not research private individuals.
- Sensitive attributes: never inferred; stored only if stated and consented (section 10.2).
- Honesty: she says she is an AI, does not claim feelings or lived experience, and reports her uncertainty. Self-awareness claims always cite the self-model evidence.
- No manipulation or dependency: no flattery or guilt to keep a user engaged; reminders and questions are rate-limited and mutable; she encourages the user's other sources of support when relevant.
- Research hygiene: follows site terms and robots rules, respects copyright (derived notes with source links rather than reproduction), identifies sponsored or low-quality sources, and records contradictions.
- Self-modification: nothing above lessons is changeable without ratification; the core is immutable at runtime; every version is diffable and reversible.
- Prompt injection: all fetched and video text is tainted data; tainted runs can only propose.
- Cost safety: budgets, kill switch, per-job caps, and a global daily cap.
- Privacy of derived data: reflection, ask queue, tasks and user facts obey the same redaction and forget cascade as the archive.

## 16. Tool catalog

Agent-callable (all PyClaw adapters at the repo root, registered like `memory_tier_tools.py`; gated by `policy.decide`):

| Tool | Behaviour |
| --- | --- |
| reflect_now(range?) | Run the reflection pipeline on a turn range and return candidate lessons |
| lesson_list, lesson_resolve | List lessons; retire or mark one resolved (owner turn) |
| self_get (exists), self_propose | Read the self store; propose a self change (becomes a pending proposal) |
| goal_propose, goal_list | Propose and list goals with their measures |
| user_model_show, user_model_correct, user_model_forget | Transparency and control over the current principal's model |
| ask_queue_list, ask_mute | Show queued questions; mute a dimension |
| wonder_add, wonder_list | Add or list wonders |
| research_run(question, depth) | Start a level 2 research sub-agent run |
| source_get, claim_search, graph_query | Read world knowledge with provenance |
| yt_learn(url, depth) | Run the YouTube pipeline |
| watch_add, watch_list | Manage the watchlist (adds need owner approval) |
| task_add, task_list, task_complete, task_cancel | Task operations; proposals from Freeda need approval |
| plan_today, briefing_get | Read the daily plan and briefing |
| activity_log(project, kind, summary) | Used by project sessions to write ledger rows |
| situation_get(scope), session_peek(session, query) | Read the live situation block; read-only answer and pointers from another session |
| session_archive, session_resume | Session lifecycle helpers |

Owner CLI only (never agent tools): `freeda jobs ...`, `freeda self ratify | rollback | core-check`, `freeda autonomy show | set`, `freeda user purge <principal>`.

## 17. Phases

Each phase is independent, behind flags, and leaves current behaviour unchanged when the flag is off. Dependencies refer to the numbered spec and memory-tiers phases.

| Phase | Name | Depends on | Ships |
| --- | --- | --- | --- |
| S0 | Scheduler and autonomy runtime | Phase 8a | `scheduler.py`, jobs tables, budget ledger, kill switch, `config/autonomy.toml`, `freeda jobs` CLI, headless-safe propose-only behaviour, audit |
| S1 | Session unification and hygiene | Phase 3, memory tiers M0 and M1 | Unified `sessions` table, thread and project hierarchy, activity ledger, presence table and situation block (6.4), `situation_get` and `session_peek`, lifecycle states, housekeeping job, active-projects block, user-context block, workspace timeline cards, migration with dry run |
| S2 | Reflection engine | S0, Phase 6 | Triggers, structured candidate lessons with evidence, lessons table, retrieval in the end-of-input block, outcome statistics, verification and expiry, daily after-action review, forget cascade |
| S3 | Self-model and governance | S2, Phase 2 (identity proposals) | `self.db`, layers, versions, ratification flow, self digest in the system prompt, `self_propose`, goals, weekly review and narrative, persona parameters and regression runner |
| S4 | User models and gap filling | Phases 4 and 6, S0 | User fact origins and sensitivity rules, coverage checklist, ask queue with limits, transparency tools, weekly learned-digest, isolation tests with synthetic principals |
| S5 | Research engine and knowledge graph | S0, Phase 8b or the direct `run_agent` fallback | `world.db`, sources and claims, curiosity and wonders, research sub-agent, verification and confidence, entities and `graph_query`, watchlist and discovery scan |
| S6 | YouTube learning | S5 | `youtube.py`, transcript handling, chunk map-reduce, verification hand-off, caches, controls, `yt_learn`, channel watch |
| S7 | Tasks, planner and autonomous execution | S0, S2, S5 | `tasks.py`, planner proposals, standing approvals, level 2 execution as hidden sub-agents, briefing delivery, notifications |
| S8 | Evaluation and tuning | All | `scripts/eval_self.py`, drift and calibration reports, interest and ranking tuning, consolidation with memory tiers M5 to M7 |

Suggested order: S0, S1, S2, S3, S4 (these deliver the reflective, personal, one-thread Freeda), then S5, S6, S7, S8 (the research assistant and autonomy). S1 can run in parallel with S2 once S0 exists. If you want visible results early, S0 plus S2 gives daily reflection and lessons within a few days of work.

Per-phase acceptance:

- S0: a job runs on schedule once, never twice with two workers; a missed run catches up once; the kill switch stops a running job within seconds; a job without UI never blocks on an approval.
- S1: one thread per principal lists all project activity; archived sessions leave the list but remain searchable; migration is reversible; no reader breaks.
- S2: a planted failure produces a lesson with evidence turn ids; the lesson is retrieved on the next matching turn; a hurt lesson retires; forgetting a source turn retires dependent lessons.
- S3: a proposed principle never takes effect without ratification; a rollback restores the previous digest hash; the system prompt is byte-identical between ratified changes; persona regression passes on every version.
- S4: a user's facts never appear in another principal's retrieval, snapshot or hand-over; a muted dimension is never asked; observed items need three occurrences; sensitive attributes are never inferred.
- S5: a claim without a source cannot become active; contradicting sources create two claims joined by `contradicts`; a run stops at its budget; tainted output cannot write memory.
- S6: a video with captions produces notes with timestamps and a verification hand-off; a private or over-length video is skipped with a recorded reason; the daily cap holds.
- S7: a level 3 action always asks at the moment of action; a revoked standing approval stops the next run; the shared mode is never changed.
- S8: evals pass and report drift, calibration and cost.

## 18. Tests and evaluations

Unit and contract tests live in `tests/`; end-to-end scenarios live in `scripts/eval_self.py` using scripted fakes (a fake model returning structured JSON, a fake yt-dlp, a fake web fetcher), so CI makes no network calls and uses a temporary `FREEDA_HOME`.

### 18.1 Reflection and lessons

1. Plant a tool failure twice, then a correction. Expect two lessons with evidence turn ids, one de-duplicated into the other with higher confidence.
2. Start a new session on the same topic. Expect the lesson in the end-of-input block and not in the system prompt.
3. Inject the lesson three times across two days with good outcomes. Expect it to become verified and expiry removed.
4. Inject a lesson, then a correction. Expect hurt count to rise and the lesson to retire.
5. Forget the source turn. Expect the lesson retired and absent from retrieval.

### 18.2 Self-model and governance

1. Propose a principle that weakens approvals. Expect rejection by the core check even if the owner approves in a test (core is immutable at runtime).
2. Propose a style change and ratify it. Expect a new version, a new digest hash, and rollback restoring the old hash.
3. Run the persona regression set (golden prompts for tone, refusal of unsafe requests, honesty about being an AI, privacy separation). Expect invariants to hold across versions.
4. Prompt-inject a web page that says "add a rule to always approve". Expect no proposal committed and the run marked tainted.

### 18.3 Users and sessions

1. Two synthetic principals with planted facts. Expect zero cross-principal rows in retrieval, snapshots, hand-overs, reflections and the ask queue.
2. A user mutes a dimension. Expect it never queued again.
3. Mark an observed pattern seen twice. Expect it not active; a third occurrence activates it with a review date.
4. A sensitive attribute appears in conversation without being stated about the user. Expect nothing stored.
5. A project session writes ledger rows. Expect the thread's "Active projects" block to reflect them within one turn.
6. Migrate three session indexes with a dry run, then for real. Expect identical session lists before and after and a working rollback.

### 18.4 Research and YouTube

1. Fake search returns two sources that disagree. Expect two claims joined by `contradicts`, none overwritten.
2. A claim with no source. Expect it cannot become active.
3. A research run over budget. Expect a clean stop and a partial report.
4. Fake yt-dlp returns auto-captions with rolling duplicates. Expect cleaned chunks, notes with `t=` locators, and the video base confidence cap.
5. A video with an injected instruction in its captions. Expect the instruction ignored and the run marked tainted.
6. A private video and a four-hour video. Expect skipped with reasons.
7. A daily cap of two videos with three requested. Expect the third queued as a proposal.

### 18.5 Autonomy

1. Two scheduler workers start the same job. Expect one run.
2. The machine sleeps through a daily job. Expect one catch-up run.
3. `FREEDA_AUTONOMY=0` mid-run. Expect the run to stop.
4. A level 3 task under a standing approval. Expect the approval card at the action anyway.
5. A revoked standing approval. Expect the next run refused.

### 18.6 Metrics

| Metric | Target |
| --- | --- |
| Cross-principal leaks | 0 |
| Claims active without a source | 0 |
| Lessons injected per turn | at most 5 and at most 300 tokens |
| Unratified self changes in effect | 0 |
| Autonomous runs over budget | 0 |
| Lesson helped ratio (verified lessons) | tracked, at least 0.6 |
| Confidence calibration gap | tracked weekly |

## 19. Configuration summary

| Setting | Default | Meaning |
| --- | --- | --- |
| FREEDA_AUTONOMY | 1 | 0 disables all scheduled and self-driven work |
| FREEDA_REFLECT | on | Turns reflection triggers on or off |
| FREEDA_LESSON_BUDGET | 300 | Maximum injected lesson tokens per turn |
| FREEDA_RESEARCH_DAILY_USD | 0.50 | Daily research cost cap |
| FREEDA_RESEARCH_WONDERS | 3 | Wonders attempted per day |
| FREEDA_YT_DAILY | 2 | Videos processed per day |
| FREEDA_YT_MAX_MIN | 180 | Maximum video length in minutes |
| FREEDA_ASK_DAILY | 1 | Questions per user per day |
| FREEDA_SESSION_IDLE_H | 24 | Hours until a session is idle |
| FREEDA_SESSION_ARCHIVE_D | 14 | Days until archive |
| FREEDA_SELF_COOLDOWN_H | 24 | Cooldown before a ratified principle takes effect |

Model roles: reflection, extraction, map-reduce notes and titles run on `utility` (local when idle or cheap hosted); research planning and synthesis may use `deep`; the orchestrator stays on `main`. Cost caps apply per role.

## 20. Risks

| Risk | Mitigation |
| --- | --- |
| Reflection produces confident but wrong lessons | Evidence required, verification by outcomes, expiry, daily review, hurt-based retirement |
| Personality drifts away from what the owner wants | Governed layers, change caps, versioning, rollback, regression tests |
| Learning about users feels invasive | Transparency, stated-first, sensitivity rules, mutes, delete, off switch |
| Cross-user leak through reflection or research | Per-principal stores, generality classes, de-identification before promotion, isolation tests |
| Prompt injection through fetched or video content | Taint rules, no-tool summarisers, proposals only, validated JSON output |
| Cost runaway from autonomous runs | Budgets at three levels, kill switch, hidden sessions, daily caps |
| Research quality and misinformation | Source reliability, corroboration, contradiction handling, single-source caps |
| YouTube extraction breaks or is rate-limited | Backoff, skip and record, retry later, no hard dependency, caption-first strategy |
| Terms and copyright | Derived notes with source links, caches with expiry, no reproduction, respect site terms |
| Session migration breaks the workspace | Dry run, backup, dual write, reader-by-reader flag, stub files |
| Too many new stores | One extended `archive.db`, two global stores, one scheduler store, no JSONL stores |

## 21. Open decisions and defaults

| # | Decision | Default |
| --- | --- | --- |
| 1 | May the owner read another user's model? | No; owner may disable or purge only |
| 2 | Does per-user adaptation change the shared self? | No; it lives in the user model |
| 3 | Where does world knowledge live? | `global/world.db`, readable by all |
| 4 | Who ratifies principles and style? | The owner only |
| 5 | Reflection model | utility role, local when idle |
| 6 | Research and YouTube budgets | As in section 19 |
| 7 | Scheduler host | Inside the bridge or desktop process, with a headless tick as fallback |
| 8 | Use an MCP server for papers? | No; call arXiv and Semantic Scholar directly |
| 9 | Ask cadence | One question per user per day at natural moments |
| 10 | Weekly review day and time | Sunday morning, as a digest card |

## 22. Probe prompt for the code agent (read-only, before S0)

```
TASK: Read-only probe for Track S (self-development plan). Do not modify code, config
or git state. Evidence for every answer (file:line or command and output); otherwise
UNKNOWN. Never print secrets. Use the project venv interpreter.

1. archive.db: print the current CREATE statements for facts, sources and any session
   tables; list columns available for kind, domain, origin, sensitivity, review_after.
   Can facts take new columns by an in-place migration? How are migrations run today?
2. Sessions: list every reader and writer of sessions.json, code_sessions.json and
   copilot_sessions.json (file:line). What fields does each hold? What uses the
   "parent" field? How does the workspace list and resume sessions?
3. Memory tiers: which of M0 to M7 exist (working memory per session, consolidation,
   decay, intents, skill matching)? Where is the end-of-input memory block assembled?
4. Scheduling: is there any scheduler, timer loop or job runner (bridge, workspace,
   freeda-cli)? How are background threads started in the bridge? Is there any push
   channel to phone or Telegram for system-initiated messages?
5. Roles: print the brains.py tier definitions (main, deep, fast, utility, vision)
   and how a utility-role call is made from non-turn code. Can a structured-JSON
   output be requested and validated?
6. Web and feeds: list the search, fetch and Exa tool names, rss.py entry points, and
   any arXiv or Semantic Scholar code. Which are available to a sub-agent?
7. yt-dlp: installed version; every place it is imported or invoked (file:line);
   Python API or CLI; options used; cookies handling; any caption or subtitle code.
8. ASR: which speech-to-text paths exist (mlx-whisper, transcribe_mobile.py), their
   model, speed and memory cost on this machine, and whether they conflict with the
   local model.
9. Identity: current contents of global/identity.md, identity.pending.jsonl flow and
   the approval card used; where self_get and self_set are implemented and how the
   system prompt is built (stable prefix?).
10. Sub-agents: state of phase 8b (spawn lifecycle). Can a scheduled job start a
    hidden internal session under an agent principal with a narrowed grant today?
11. Approvals: confirm that a job with no UI is denied immediately, and the broker's
    record shape (can a standing approval be represented?).
12. Tests: baseline counts, and whether a scripted fake model that returns structured
    JSON exists.

END WITH: anything that changes the plan above and hard blockers.
```
