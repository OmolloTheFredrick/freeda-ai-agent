# Freeda Master Development Plan

Version 1 (rev 2), 2026-11-25. One plan for the repository as it actually is.
Owner: the repo's owner (Fred). Working interpreter: `.venv/bin/python`.
Rev 2: cites the Track S design doc (`139887f`) and adds the W↔S mapping (§3.1).

This document consolidates and orders the tracks that exist in this repository —
principals / memory / sessions / agent policy (Spec v3), the memory tiers, the
model tiers and router, code mode on PyClaw (Spec §22, C-track), cross-surface
live turns and folds, and the self-development track (Track S — autonomy,
reflection/lessons, self model, user models, research, YouTube, tasks — designed
in `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`). It is the single roadmap; the deeper
rationale stays in the documents listed in §0.2.

**Authority.** Where this plan and an earlier document disagree on *fact*, this
plan wins and the finding is recorded as a decision. Where they disagree on
*scope or order*, this plan wins. It does not replace the grounding in the
source documents; it points at them.

Grounding rule for the whole document: every "built" claim carries a file or
command observed on `main` at commit `284dc4b` on 2026-11-25. Everything not
observed is marked **UNKNOWN** with what was checked. (The Track S design doc
landed in `139887f`, a docs-only commit that does not change the baseline.)

---

## 0. How to read this plan

### 0.1 What this plan corrects

An earlier draft of a master plan (produced with little project context) is the
starting point. Corrections, each grounded:

| Draft says | Reality (observed) |
| --- | --- |
| Cites **"Spec v2"** as authority (`Spec §n`). | The authority is **Spec v3** (`docs/Freeda Principals, Memory, Sessions and Agent Policy (Implementation Spec v3).md`). v2 also exists. Cite v3. (Minor: the v3 file's own H1 line still reads "Implementation Spec v2" — a mislabel in the file, not in this plan.) |
| Cites `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md` (`SD §n`) for reflection, self model, user models, research, YouTube, autonomy, unified sessions. | **The file now exists** (`docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`, added `139887f`, 702 lines, phases **S0–S8**). It landed after this draft was first grounded, so the `SD §n` citations are now backed and the tracks are sourced requirements. Its phases map to this plan's W-phases in **§3.1**. The doc's own "Builds on: Spec v2" line is a mislabel — **Spec v3** remains authority (§0.2). |
| Memory tiers "M0, M1 … status is UNKNOWN: confirm in W0". | **M0–M7 are all built and green** (`docs/MEMORY_TIERS_PLAN.md` marks each ✅ DONE; modules `freeda_core/working.py`, `mem.py`, `retrieve.py`, `extract.py`, `consolidate.py`, `skill_match.py` and their tools exist). The draft's whole W3 is already done. |
| "A capability registry and absolute compaction cap are not built." | **Both are built.** `freeda_core/models.py` is the registry and roles (decision `0032`); `FREEDA_COMPACT_ABS_TOKENS` (default 120,000) is the absolute cap (`freeda_core/compaction.py`). What is *not* built from that track is a **model `data_policy`** (no `may-train`/`no-train` field exists). |
| Baseline "**653 after C3**". | Current baseline is **692 passed** (`pytest tests/ -q`, 2026-11-25, `main@284dc4b`). C3→C4→C5a→the routing plan and the mode-poisoning fix all added tests. |
| Says `docs/PROJECT_ATLAS.md` / "atlas". | The atlas was at the repo root, `PROJECT_ATLAS.md`, and moved to `docs/PROJECT_ATLAS.md` on 2026-12-01; it is **stale** (updated 2026-10-27; it says "No configured automated Python test suite", which is now false). Cite it as a structural map only, never for status. |
| `config/models.toml`, `config/autonomy.toml`. | No `config/models.toml` exists; the registry is seeded **in code** (`freeda_core/models.py`) from `context_utils` and `brains`. No `config/autonomy.toml` exists yet (nothing to load). `config/` holds only `access.example.toml`; users' real `access.toml`/`agents.toml` live under `~/.freeda/config/`. |
| `scripts/eval_continuity`. | Does not exist. The harnesses are `scripts/eval_memory.py` and `scripts/eval_recall.py` only (`probe_models.py` is untracked — leave it alone). |
| Missing entirely. | The draft **omits the cross-surface live-turn / fold track** (`docs/LIVE_TURNS_AND_CHAT_FOLDS.md`) — mobile shipped, server Phases 1–2 shipped, the desktop fold open. This plan adds it as **W16**. It also omits the **model tiers / router** track (`docs/MODEL_ROUTING_PLAN.md`), now largely built. |
| "Known open items … desktop process restart". | Snapshot hardening is **already done** (`063ea81`: "liveness on every hit, forget wipes the cache, atomic writers"; `freeda_core/snapshot.py` `_recorded_ids_live`, `_guard`, `paths.write_private`). The empty item is documenting the restart procedure — folded into W0. |

### 0.2 The documents this plan composes

| Short name used here | File | Role |
| --- | --- | --- |
| **Spec v3** | `docs/Freeda Principals, Memory, Sessions and Agent Policy (Implementation Spec v3).md` | Principals, memory, sessions, agent policy; §20 continuity. Authority on concepts. |
| **base plan** | `docs/IMPLEMENTATION_PLAN.md` (rev 2) | The grounded build order for Spec phases 0–9 and §22. |
| **tiers plan** | `docs/MEMORY_TIERS_PLAN.md` (rev 1) | M0–M7 memory-tier build order. |
| **tiers doc** | `docs/FREEDA_MEMORY_TIERS.md` | The memory-tier design rationale. |
| **routing plan** | `docs/MODEL_ROUTING_PLAN.md` (rev 1) | Model tiers, per-turn router, cost cap, new modes. |
| **live-turns doc** | `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` (rev 28) | Cross-surface live turns and Claude-style folds. |
| **recent-updates plan** | `docs/RECENT_UPDATES_PLAN.md` | One "what's new" digest across news, Jira, email, work and banking; R1 registry behind `FREEDA_RECENT_UPDATES`, R2 live notices, R3 more sources. |
| **self-dev plan (SD)** | `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md` (v1, `139887f`) | Track S design: scheduler, sessions, reflection, self model, user models, research, YouTube, tasks; phases S0–S8. Detailed source for W4/W5/W8–W13/W15. |
| **atlas** | `docs/PROJECT_ATLAS.md` (2026-10-27) | Structural map. Stale on status. Do not cite for status. |
| **decisions** | `docs/decisions/NNNN-*.md` | One per resolved question; template in `docs/decisions/README.md`. Highest today is **0081**. |

The self-development design document exists (`docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`,
Track S, commit `139887f`). The W8–W13 tasks here are the same work at a coarser
grain; where they differ, the **self-dev plan (SD) wins on detail**, while this
plan wins on order and grounding. **§3.1** maps each W-phase to its S-phase.

### 0.3 Working protocol (applies to every phase)

1. Work one phase at a time, in the order of §3. Do not start phase N+1 until N's
   acceptance criteria pass and its report is written.
2. Each phase gets a branch `feat/<id>-<slug>`, small commits, and a flag
   (§0.5). Flag off means behaviour byte-identical to before the phase.
3. Begin every phase with its **pre-checks**. They are read-only. Write the
   answers to `docs/decisions/<NNNN>-<slug>.md` (next free number; last known
   **0039**). If a finding contradicts this plan, stop and flag it — do not work
   around it.
4. Mark anything you cannot confirm **UNKNOWN** with what you checked. Never
   guess a signature, flag, path or payload shape.
5. Never print or commit secrets (keys, tokens, auth files, `.env` values).
   Describe their shape only.
6. Tests make no network calls and use the `freeda_home` fixture
   (`tests/conftest.py`) — never the real `~/.freeda`.
7. Quote every path: the project path contains a space
   (`/Users/fredomollo/Documents/Agentic Work/freeda-ai`).
8. Leave untracked and unrelated files alone (currently `freeda-cli/build/`,
   `probe_models.json`, `scripts/probe_models.py`). Preserve uncommitted work
   when branching.
9. Do not edit the vendored `pyclaw/` checkout. The runtime PyClaw is the
   installed package in `.venv` (the repo's `pyclaw/agent/` is broken/unused —
   base plan §5, C1 pre-checks).
10. Policy changes, identity ratification and approval grants are never agent
    tools. They are owner CLI commands or approvals-broker records.
11. When a phase touches the bridge, the desktop workspace, or
    `agent.py` / `context.py` / `local_qwen_client.py`, restart the mobile
    bridge and the desktop workspace after merge and **verify** with
    `bridge.info` (`startedAt` advanced, `uptime` reset) — see §0.6.

### 0.4 Definition of done for a phase

- All tasks complete; acceptance criteria pass.
- `pytest tests/ -q` green; `scripts/eval_memory.py` and `scripts/eval_recall.py`
  unchanged or improved; any new eval script green.
- A decision record for every pre-check and every deviation.
- `docs/IMPLEMENTATION_PLAN.md` gains an entry for the phase (what, commits, test
  counts, decision numbers, what remains open).
- Flag defaults documented; rollback described (§0.7).
- A report in the format of §0.8.

### 0.5 Flags

Each phase ships behind the environment flag named in its section. Default `0`
until acceptance passes and the owner approves; then flip the default in a
separate commit. Never remove a flag in the same release that flips it.
Recognised today: `FREEDA_CODE_NATIVE` (`freeda_core/coding_agents/__init__.py`),
`FREEDA_MEMORY`, `FREEDA_ARCHIVE`, `FREEDA_COMPACT_ABS_TOKENS`,
`FREEDA_SNAPSHOT_TTL`, `FREEDA_WORKING_BLOCK_CHARS`, `FREEDA_MEMORY_BUDGET`,
`FREEDA_RECALL_MS`, `FREEDA_DECAY_DAYS`, `FREEDA_REFLECTION_TZ`,
`FREEDA_TURN_BUDGET`, `FREEDA_SONGINFO_MODELS`. Flags a future phase proposes
(`FREEDA_AUTONOMY`, `FREEDA_SESSIONS_V2`, `FREEDA_AGENT_SPAWN`, `FREEDA_SELF`,
`FREEDA_USER_MODEL`, `FREEDA_RESEARCH`, `FREEDA_YT_LEARN`, `FREEDA_TASKS`,
`FREEDA_MULTIUSER`) do not exist in the tree yet.

> Note: `FREEDA_CODE_NATIVE` is **not set** in the repo's `.env`, so native code
> mode (C2–C5a) is **inert in the running app** until it is turned on.

### 0.6 Restart and verify (bridge + workspace)

- Mobile bridge: `.venv/bin/python mobile_bridge.py --restart` (sends `SIGHUP`;
  the bridge finishes the current turn, then re-executes in place, same PID). It
  waits for an idle turn before re-executing; `FREEDA_BRIDGE_RESTART_MAX_WAIT`
  (default 1800s, `0` = indefinitely) is a safety valve for a genuinely stuck
  turn, so a long turn is never cut mid-stream (decision 0053).
- The Projects list is folder-oriented: OpenCode can list one folder under a git
  project id and a directory id, so the normaliser folds those into a single row
  that carries every id, and sessions load for all of them (decision 0054).
- Verify: read `bridge.info` over the WS port (default 18789, script needs
  `PYTHONPATH=.`) and compare `startedAt`/`uptime`. PID file:
  `~/.freeda/mobile_bridge.18789.pid`. The PID stays the same across an
  in-place restart, so **compare `startedAt`, not the PID**.
- Desktop workspace: an in-place restart **waits for the running turn** to finish
  (so its reply is logged and its streamed work is not lost), then re-execs; a
  stuck turn is waited out to a cap and closed `stopped` with a neutral "the
  workspace restarted" note, never an error. Refreshing the live turn no longer
  draws a second row while this window is already streaming it. `live_turn` also
  reconciles a turn whose driver process has exited (decisions 0058, 0059).
  Because `before_restart` runs in the image being replaced, a change to that
  wait takes effect on the restart **after** the one that loads it; to deploy
  such a change without cutting the running turn, have the outgoing image finish
  the turn first (for example queue the SIGHUP behind the turn).

### 0.7 Data migrations and rollback

Every schema change is an in-place, idempotent migration with: a dry run that
prints the SQL and affected row counts, a backup to
`~/.freeda/backups/<timestamp>/` before a real run, and a version row so reruns
do nothing. Additive columns are nullable or defaulted; destructive changes are
forbidden unless the phase says so. Rollback: flip the flag; for migrations,
restore from the backup; for config, the previous file is kept as `*.bak`.
Rollback must not lose data created while the phase was on.

### 0.8 Phase report format

Files changed; tests (counts before and after); eval results; behaviour
differences with the flag off (should be none); decisions written; anything
marked UNKNOWN; follow-ups; and the exact commands to verify.

### 0.9 Stop-and-ask conditions

Stop and ask the owner before: any change to the immutable core of the self
model; enabling autonomy level 2 or above; any destructive migration; raising a
budget cap; contacting an external service not already used; enabling a feature
that reads another user's data.

### 0.10 Modules you will touch (confirmed present)

Root: `assistant.py`, `local_qwen_client.py`, `agent.py`, `context.py`,
`context_utils.py`, `surface.py`, `brains.py`, `router.py`, `cost.py`,
`approvals.py`, `approval_relay.py`, `code_backend.py`, `codex_agent.py`,
`copilot_agent.py`, `opencode_permissions.py`, `workspace.py`,
`mobile_bridge.py`, `live_turn.py`, `reasoning_store.py`, `skill_tools.py`,
`session_tools.py`, `media_player.py`, `media_tools.py`, `rss.py`,
`exa_tool.py`, `simple_web_search_tool.py`, `ytsearch.py`;
tool adapters `memory_tier_tools.py`, `memory_file_tools.py`,
`code_task_tools.py`, `working_tools.py`, `skill_connection_tools.py`,
`recall_tools.py`, `reflection_tools.py`, `approvals.py`.

`freeda_core/`: `access.py`, `policy.py`, `agents.py`, `archive.py`,
`recall.py`, `redact.py`, `compaction.py`, `audit.py`, `session_model.py`,
`snapshot.py`, `mem.py`, `working.py`, `retrieve.py`, `extract.py`,
`consolidate.py`, `skill_match.py`, `segment.py`, `inject.py`, `memory_files.py`,
`migrate_memory.py`, `paths.py`, `models.py`, `status.py`, `reflection.py`,
`opencode_abort.py`, `codetools.py`, `coding_agents/` (`base.py`, `opencode.py`,
`codex.py`, `copilot.py`). Confirm each still exists before editing it (W0).

---

## 1. Current state (grounded, `main@284dc4b`, 2026-11-25)

Observed baselines:

| Check | Result | Command |
| --- | --- | --- |
| Test suite | **692 passed** | `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q` |
| Memory eval | **41/41** | `PYTHONPATH=. .venv/bin/python scripts/eval_memory.py` |
| Recall eval | **11/11** | `PYTHONPATH=. .venv/bin/python scripts/eval_recall.py` |

All three were re-run on 2026-11-25 against `main@284dc4b` for this revision.

Status by track:

| Track | Status |
| --- | --- |
| Spec phases 0–7 (base plan) | **Implemented & tested**: hardening/token (0); principal + `policy.decide` (1); markdown memory split (2); session model + visibility (3); archive + recall + redaction + forgetting + pre-turn retrieval (4); compaction + hand-over + continuity (5); facts + memory inbox (6); chronicle + snapshot (7). |
| Spec phase 8 | **8a done** (`freeda_core/agents.py`, decision `0033`); **8b (spawn + OpenCode compile) not built**. |
| Spec phase 9 (non-owner identity) | **Deferred / not built**. |
| Memory tiers M0–M7 | **All implemented & tested** (tiers plan §6: working, mem/facts, retrieval, extractor+inbox, consolidation+decay, skill connection, intents+observability). |
| Model tiers + router + cost cap + new modes | **Implemented**: `brains` tiers, `router.py`, `cost.py`, `utility` pinning, modes `research/review/guest/ambient/voice` (routing plan §4; tests `test_model_tiers.py`, `test_router.py`, `test_cost.py`, `test_background_tier.py`, `test_new_modes.py`). |
| Model registry + roles + absolute cap | **Implemented** (`freeda_core/models.py`, decision `0032`; `FREEDA_COMPACT_ABS_TOKENS`). **Data policy not built.** |
| Snapshot hardening | **Implemented** (`063ea81`: liveness on every hit, forget wipes cache, atomic writers). |
| Prompt store | **Implemented** (`freeda.prompts.json` + `prompts.py`, decision `0060`): every Freeda-authored system prompt lives in one JSON, authoritative at runtime with a byte-identical fallback; the vendored `pyclaw` package and the per-turn harness notes are out of scope. |
| Code mode C1–C5b | **Implemented**: adapters behind `FREEDA_CODE_NATIVE`; `code_task` family for OpenCode/Codex/Copilot; jail tools; `inplace`/`worktree` isolation; single approved re-run; archive ingestion of runs as hidden sessions; nested sub-agent timeline carried to the desktop and the phone frame. **C5c–C6 not built.** |
| Cross-surface live turns | **Mobile PoC + server Phases 1–2 shipped**; desktop session-scoped adopt (Phase 3.2) and the desktop turn fold (Phase 3.1) shipped; phone session-scoped adopt (Phase 3.3), the "live in another chat" badge (Phase 3.3, decision 0045) and the notice split (Phase 3.4) shipped; Phase 4 fold polish shipped (decision 0046), the desktop narration fold shipped (decision 0047), the phone's remote-turn narration fold shipped (decision 0048), the watched-turn bubble fix shipped (decision 0049), the phone tail fix shipped (decision 0050) and the live-narration persistence shipped (decision 0051); Phase 5 orbs: the **smoother fan shipped** (decisions 0065, 0068, 0069, superseded by 0070; a 0072 attempt to blank the prompt box for the frame change was reverted, 0074; the cause was then removed by giving the layers their own windows — first two behind `FREEDA_MINI_SPLIT` off by default, 0075, now three: a fixed orb window, an app-fan window and a prompt-box window, **on by default with `FREEDA_MINI_SPLIT=0` to opt out**, 0078); the launch icon for the large orb (a fan marker that wears the launcher's Dock face and raises or starts the big orb) and one Dock identity for both orbs **shipped** (decision 0076); a hide toggle for a standalone orb remains open (live-turns doc rev 28, status note 2026-11-27). |
| Daily self-reflection (digest) | **Implemented** (`freeda_core/reflection.py`, decision `0027`) — this is the *daily "what did I do" digest*, not the lessons engine (W8). |
| Self model governance | **Only seeded**: `self_get`/`self_set` write `global/identity.md` via the approval queue (Phase 2, decision `0005`). No `self.db`, versions, ratification CLI, or digest. |
| Not built | Scheduler/autonomy runtime; unified session store + activity ledger + presence + situation; agent 8b spawn; code C5c–C6; lessons reflection engine; governed self model; user models; research engine + knowledge graph; YouTube learning; tasks/planner/briefing; multi-user (Phase 9); model data policy; desktop live-turn fold. No `FREEDA_AUTONOMY` / `FREEDA_TASKS` / `FREEDA_SELF` / `FREEDA_RESEARCH` / `FREEDA_MULTIUSER` appears anywhere in the tree. |

### 1.3 Eval harnesses

`scripts/eval_memory.py` and `scripts/eval_recall.py` are the two harnesses
wired into the plan's definition of done. Both were re-run on 2026-11-25 against
`main@284dc4b`: `eval_memory` **41/41**, `eval_recall` **11/11**.

---

## 2. Invariants (do not violate in any phase)

1. **Principal first**: no data access, tool call or session lookup without a
   current principal (`freeda_core/access.py`). Fail closed.
2. **Isolation by construction**: per-principal stores; the world and self stores
   hold only sourced or ratified content.
3. **Provenance**: every derived record (summary, fact, lesson, claim, task, self
   item) links to its sources (`sources` table) so redaction and forget cascade.
4. **Lossless archive, lossy working set**; recall by pointer; compaction never
   edits the archive.
5. **Stable system-prompt prefix**: it changes only when a ratified self version
   lands. Retrieved memory, lessons, situation and briefing go at the **end of
   the user input** within budgets, and are stripped before recording (see
   `freeda_core/inject.py`).
6. **Never block a user turn on maintenance** (`consolidate`, retrieval,
   reflection all best-effort).
7. **Tool output and fetched content are untrusted data.** A tainted run can
   propose but cannot commit memory, self or tasks.
8. **No self-escalation.** The autonomy ladder tops out at level 3 (side effects
   only with a per-action approval at the moment of action). A job with no UI
   proposes; it never waits on an approval.
9. **Budgets and kill switches on everything autonomous** (tokens, cost, seconds;
   `FREEDA_AUTONOMY=0`).
10. **Every denial names its gate** (`policy.explain`); every autonomous action is
    audited by id and counts, never content.
11. The assistant is **Freeda**, is honest that it is an AI, and does not claim
    feelings or lived experience.

---

## 3. Roadmap

Order is by dependency. Sizes: **S** ≈ a day, **M** ≈ a few days, **L** ≈ a week
or more. "DONE" rows are kept for context and need only a verification pass.

| ID | Name | Status | Depends on | Size | Flag |
| --- | --- | --- | --- | --- | --- |
| W0 | Reconciliation, verification & baselines | part done | — | S | none |
| W1 | Snapshot hardening + restart procedure | **done** (document residual) | W0 | S | none |
| W2 | Model registry, roles, compaction cap | **done** | W0 | — | — |
| W2b | Model data policy + structured `utility_call` + Responses adapter | open | W2 | M | `(config)` |
| W3 | Memory completion M0–M7 | **done** | W0 | — | `FREEDA_MEMORY` |
| W4 | Scheduler and autonomy runtime | open | W0, W2b | M | `FREEDA_AUTONOMY` |
| W5 | Session unification, activity ledger, presence, situation | open | W0, W3 | L | `FREEDA_SESSIONS_V2` |
| W6 | Agent policy 8b: spawn lifecycle + OpenCode compile | open | W4 | M | `FREEDA_AGENT_SPAWN` |
| W7 | Code mode completion (C5b→C6) | open | W5, W6 | L | `FREEDA_CODE_NATIVE` |
| W8 | Lessons / reflection engine | open | W4, W3 | M | `FREEDA_REFLECT` |
| W9 | Self model and identity governance | open | W8 | L | `FREEDA_SELF` |
| W10 | User models and gap filling | open | W3, W4 | L | `FREEDA_USER_MODEL` |
| W11 | Research engine and knowledge graph | open | W4, W6 | L | `FREEDA_RESEARCH` |
| W12 | YouTube learning | open | W11 | M | `FREEDA_YT_LEARN` |
| W13 | Tasks, planner, briefing, autonomous execution | open | W4, W8, W11 | L | `FREEDA_TASKS` |
| W14 | Identity for non-owners (Spec phase 9) | open (deferred) | W5, W6 | L | `FREEDA_MULTIUSER` |
| W15 | Evaluation, drift monitoring and operations | partial | all | M | none |
| W16 | Cross-surface live turns: desktop fold + polish | partial | W0 | L | none |

Suggested order for value: **W0 → W2b → W16.1 → W4 → W8**, then **W5/W7** to finish
the unified surface and code mode. W4 and W8–W13 are the self-development stack;
their detailed design now exists as **Track S** (`docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`,
mapped in §3.1). W14 is triggered by need (a second person, or a device that
cannot join the tailnet), not by the calendar.

### 3.1 Mapping to Track S

`docs/FREEDA_SELF_DEVELOPMENT_PLAN.md` (Track S, phases S0–S8) is the detailed
design behind the self-development W-phases. When detail differs, SD wins; this
plan still wins on order, grounding and the §0.4 definition of done.

| This plan | Track S | What S adds |
| --- | --- | --- |
| W4 | **S0** | Scheduler/autonomy runtime, `jobs.db`, budget ledger, kill switch, `freeda jobs` CLI. |
| W5 | **S1** | Unified `sessions` table, activity ledger, presence, situation block, migration. |
| W8 | **S2** | Reflection engine: triggers, evidence-backed lessons, verification and expiry. |
| W9 | **S3** | `self.db`, governed layers, ratification flow, self digest, persona regression. |
| W10 | **S4** | User models, origin discipline, coverage/gap queue, transparency tools. |
| W11 | **S5** | `world.db`, curiosity, research sub-agent, source verification, graph. |
| W12 | **S6** | YouTube metadata/transcript/chunk pipeline, controls, `yt_learn`. |
| W13 | **S7** | Tasks, planner, briefing, level-2/3 execution as hidden sub-agents. |
| W15 | **S8** | `eval_self`, drift/calibration reports, tuning. |

W6 (agent 8b) and W7 (code mode C5b–C6) are **not** in Track S; S0/S1 assume them
as prerequisites. Each mapped W-phase inherits SD §17's acceptance criteria, with
this plan's §0.4 report and flag rules on top. Run the phase's SD **VERIFY** probe
(section 22 of SD) and record it in `docs/decisions/` before building.

---

## W0. Reconciliation, verification and baselines

Goal: close every unknown before building; no code changes. Much of this was the
draft's W0/W1/W3 verification — those are now largely answered.

Tasks:

1. Record the baselines: `pytest`, `eval_memory`, `eval_recall` (refresh §1).
2. Confirm each module in §0.10 still exists (the draft's list, plus the ones it
   missed: `router.py`, `cost.py`, `freeda_core/working.py`, `mem.py`,
   `retrieve.py`, `extract.py`, `consolidate.py`, `skill_match.py`,
   `reflection.py`, `models.py`).
3. Probe and record (one decision record each, file:line evidence, UNKNOWN where
   unproven):
   a. `archive.db` current CREATE statements — now include `turns`, `summaries`,
      `sources`, `facts`, `fact_events` (`freeda_core/archive.py:37–91`); confirm
      in-place migrations and how `_migrate` runs.
   b. Every reader/writer of `sessions.json`, `code_sessions.json`,
      `copilot_sessions.json`, `session_principals.json`; the `parent` field; how
      the workspace lists, adopts and resumes sessions. (W5 depends on this.)
   c. Memory-tier coverage: **answered — M0–M7 done**; record the module list as
      the evidence and close this item.
   d. Scheduling and push: confirm none exists (`jobs.db`, timer loop, or push to
      phone/Telegram for system-initiated messages). Today the only scheduling is
      `pyclaw/pyclaw/agent/cron.py` in the *vendored* checkout (unused).
   e. Roles and structured output: `models.py` roles and `brains.chain`; whether
      a structured-JSON utility call exists (`freeda_core/models.utility_summariser`
      returns text; no schema-validated JSON helper — record as the W2b gap).
   f. Web/feeds tools: confirm `exa_tool.py`, `simple_web_search_tool.py`,
      `rss.py`, `ytsearch.py`, and which tools a sub-agent could use.
   g. yt-dlp: installed version and every invocation (`ytsearch.py`,
      `media_*`, `video_player.py`); Python API vs CLI; cookie handling; caption
      code (W12 needs this).
   h. Speech recognition: mlx-whisper paths, model, cost (`load-mlx-whisper.py`,
      `dictate.py`, `transcribe_mobile.py`).
   i. Identity flow: `global/identity.md`, `identity.pending.jsonl`, the approval
      card, `self_get`/`self_set`, and how the system prompt is built.
   j. Sub-agents: state of 8b; whether a hidden internal session under an agent
      principal with a narrowed grant can be started today (the C5a ingestion path
      suggests yes for `code_task`; a general `spawn_agent` does **not** exist).
   k. Approvals: confirm a no-UI job is denied immediately; the request record
      shape; whether a standing approval can be represented (`approvals.py`).
   l. Code mode: is provider-timeout rotation classification done? (C4 records
      quota rotation *before tools ran*; verify the timeout case explicitly.) Is
      there a mobile watcher for Codex/Copilot events outside `assistant.ask`
      (base plan C1 pre-check says none)? OpenCode standalone vs shared-server
      config delivery (W7 needs this).
   m. A fake model returning structured JSON for tests — check `tests/` fakes
      (`test_models.py`, `test_router.py`) and reuse.
4. Update `docs/IMPLEMENTATION_PLAN.md` with the baselines and the new
   open-items list; fold the "desktop process restart" item into §0.6.

Acceptance: every item answered or marked UNKNOWN with reasons; baselines
recorded; blockers listed.

---

## W1. Snapshot hardening and restart procedure — DONE (verify only)

Already shipped in `063ea81`: cache hits re-check liveness
(`freeda_core/snapshot.py` `_recorded_ids_live`/`_live_fact_ids`), `forget` wipes
the principal's cache, and writes are atomic and locked
(`paths.write_private` + `_guard`). `tests/test_snapshot.py` covers it (16 tests).

Residual task: document the bridge/desktop restart procedure (§0.6) in `docs/`
and confirm the desktop workspace process runs the current code. No flag.

---

## W2. Model registry, roles, compaction cap — DONE

`freeda_core/models.py` is the registry and role resolver (decision `0032`);
`FREEDA_COMPACT_ABS_TOKENS` (default 120,000) is the absolute cap
(`freeda_core/compaction.py:49,89`); the routing plan's tiers, router, cost cap
and `utility` pinning are built. Nothing to do here except the residual in W2b.

---

## W2b. Model data policy, structured utility calls, Responses adapter

Goal: keep private memory away from models that may train on it, give background
code one validated-JSON helper, and reach Responses-style endpoints if wanted.

Pre-checks: `models.py` structure and `utility_summariser`; Token Harbor
`/models` output for real windows/capabilities (use the provider listing, not
marketing); whether PyClaw's provider layer can reach Responses/Messages-style
endpoints (**UNKNOWN** today — `ENDPOINTS["responses"] = False` in `models.py`).

Tasks:

1. Add a `data_policy` field per model (`local`, `no-train`, `may-train`) to the
   in-code registry, seeded sensibly; free `:free` routes default to `may-train`
   until the provider terms say otherwise (record the finding).
2. Enforce it: retrieval and hand-over drop owner-private and sensitive items
   when the active model's policy is `may-train`; outbound prompts to hosted
   models pass a secret-redaction step (`freeda_core/redact.py` exists).
3. `freeda_core/llm.py` (or an addition to `models.py`): a
   `utility_call(prompt, schema=None, role="utility")` helper that returns
   validated JSON (retry once on schema failure), records tokens/cost in a budget
   ledger hook (stub until W4), never blocks a turn, honours the kill switch.
4. Inject the utility callable into snapshot generation through the existing
   `summariser` seam (`models.utility_summariser`, decision `0031`).
5. Responses-style adapter **only if** the pre-check shows PyClaw cannot reach
   those endpoints and the owner wants those models; else record as deferred.
   (Optional: move the registry to a `config/models.toml` the owner can edit —
   not required, and not present today.)

Tests: registry policy parsing; data-policy filtering on a fake `may-train` model;
schema-validated utility call with a fake model; snapshot summariser injection.

Acceptance: a `may-train` model never receives owner-private items; flag off
leaves current behaviour.

---

## W3. Memory completion — DONE

M0–M7 are built and green (tiers plan §6). Nothing to build; W0 records the
evidence. Future memory work (embeddings behind the `recall` interface, an
owner-gated near-duplicate merge in `consolidate.decay`) is optional and not on
the critical path.

---

## W4. Scheduler and autonomy runtime

Goal: a safe place for anything that runs without a user turn. **Design: the
draft's SD references are unbacked — this section is proposed scope; write a
design doc and pre-checks first.**

Pre-checks: W0 items d and k.

Proposed tasks:

1. `~/.freeda/state/jobs.db` with `jobs`, `job_runs`, `budget_ledger`,
   `approvals_standing`.
2. `freeda_core/scheduler.py`: a tick loop in the bridge or desktop process (60 s)
   and a `freeda jobs tick` for headless use; row locks with `lock_until`;
   catch-up once on wake; jitter; idle-aware heavy jobs; per-job and global
   budgets checked before and during a run (via the sub-agent `abort_event`).
3. `config/autonomy.toml` loader and validator (job kinds, levels, tool
   allowlists, domains, budgets, quiet hours). Missing or invalid ⇒ level 0.
4. `freeda_core/autonomy.py`: levels 0–3, standing approvals as broker records
   (scope, budget, expiry, revoked); level 2 only; level 3 never pre-run.
5. Kill switch `FREEDA_AUTONOMY=0` and `freeda jobs kill`.
6. Headless-safe approvals: a job with no UI converts any needed approval into a
   proposal row and stops.
7. Audit every run (id, counts, cost); fill the budget ledger from W2b.
8. CLI: `freeda jobs list | run <id> | pause <id> | resume <id> | kill`. Never
   agent tools.

Tests: two workers contend for one job (one runs); a missed daily job catches up
once; the kill switch stops a running job within seconds; a job needing approval
writes a proposal and stops; invalid config means nothing runs; a standing
approval cannot cover level 3.

Acceptance: the above; all autonomous work is bounded and audited; flag off
leaves current behaviour.

---

## W5. Session unification, ledger, presence, situation

Goal: one aware thread per principal, tight project sessions, one session store,
and awareness of everything happening around her.

Pre-checks: W0 item b in full (all readers and writers of the four session
indexes).

Tasks:

1. Unified `sessions` table in the principal store with the fields in Spec §10.1
   plus `state`, `last_turn`, `thread`, `entities`. A read-through compatibility
   layer serves the old JSON files; dual-write for one release; switch readers
   behind `FREEDA_SESSIONS_V2`; retire the JSON files only in a later release with
   a stub.
2. Thread and project hierarchy: one chat thread per principal; project sessions
   are children (`parent`). Telegram, phone, TV and desktop resolve to the same
   thread.
3. Lifecycle: idle after 24 h, archived after 14 d (hidden from lists, still
   searchable); a nightly housekeeping job removes empty sessions older than a
   day and merges accidental same-day duplicates; titles generated once after
   three turns and never regenerated automatically.
4. `activity` ledger written by project sessions, `code_task` start/end, and
   decisions; each row records the entity ids it touched.
5. `presence` table (live): active sessions and surfaces, running `code_task`
   runs and jobs with elapsed time, pending approvals and proposals, last event
   per session.
6. Situation block: Now (presence), Today (ledger), Related (summaries and
   ledger matched by entities/keywords), ≈400 tokens, at the end of the input,
   only when changed or relevant. Project sessions also get sibling status and
   the thread's open commitments.
7. Tools: `situation_get(scope)`, `session_peek(session, query)` (read-only,
   scope-checked, redacted, pointers), `activity_log`, `session_archive`,
   `session_resume`.
8. Workspace: one timeline in the thread where project events appear as
   collapsible cards linking into the project session; archived sessions leave
   the list.
9. Migration with dry run, backup and rollback (§0.7); counts must match before
   and after.

Tests: migration round-trip; one thread per principal across surfaces; archived
sessions searchable but unlisted; the situation block changes only when something
changed; `peek` never imports a transcript; a second principal never sees
presence or ledger.

Acceptance: as above, plus a reversible migration with identical session lists.

---

## W6. Agent policy 8b: spawn lifecycle and OpenCode compile

Goal: PyClaw sub-agents and a spawn lifecycle shared by coding agents,
researchers and autonomous jobs. (8a — the schema and narrowing algebra — is
built: `freeda_core/agents.py`, decision `0033`.)

Pre-checks: W0 item j; the installed `run_agent` behaviour for a throwaway
session (`SessionManager(Path("/dev/null"))` — VERIFY), a narrowed tool list, its
own model and `abort_event`; the OpenCode permission-rule schema (ordered
`{action, resource, effect}`, deny wins) and how compiled rules reach the process
(standalone per task, or reload — decided with W7).

Tasks:

1. `agents.toml` tiers (loaded from `~/.freeda/config/agents.toml`): `main`,
   `sub`, `sub_sub`, plus `researcher` (read-only + network, tainted) and
   `autonomous` (level 2 read-only). Narrowing exists; add spawn limits (depth,
   children, concurrency) and budgets.
2. `agent_spawn_tools.py`: `spawn_agent(task, tier, tools?)` running a nested
   `run_agent` with a throwaway session, the narrowed list, a model role and the
   parent's `abort_event`; the child is an agent principal (kind `agent`, `parent`
   set) in a hidden internal session; its result is a structured summary, status
   and cost; its session is ingested into the parent's archive **the way C5a does
   for `code_task`** (`archive.ingest_subagent`).
3. Approvals bubble up: a sub-agent cannot approve; the request reaches the owner
   with the chain label in `ApprovalRequest.meta`; a no-UI request denies.
4. Taint propagates upward from child to parent.
5. OpenCode compile: translate a tier grant into the permission-rule array for
   the chosen delivery mechanism (decided in W7).
6. `list_all_tools` names the agent gate; audit every spawn, denial and approval
   by id and counts.

Tests: a grandchild cannot use a tool its parent lacks; past `max_depth` is
refused with the gate named; no tier can reach the policy-editing tools;
compiled permissions match the tier; a tainted child result cannot commit memory;
cancelling the parent stops children.

Acceptance: as above; flag off leaves `code_task` unchanged.

---

## W7. Code mode completion (C5b → C6)

Goal: finish code mode on PyClaw so native mode can become the default. C5a
(archive ingestion) and C5b (nested timeline, decision `0111`) are done. Still
open: listing from the session model, retiring the conversation log and handoff.

Pre-checks (record decisions): OpenCode 2.3.x shared-server behaviour (does
`opencode run` attach to a background server that owns sessions/config/
permissions; does killing the child stop server-side work; does a changed config
apply on the next `run` or only after reload/standalone; which per-run permission
mechanism exists — quote `--help`); Codex alpha payloads (capture, do not
hard-code); Copilot real event sequence (or SDK types if unauthenticated —
**the Copilot account is out of monthly quota, HTTP 402, so its paths are
fake-tested only**); whether provider request timeouts already rotate before
tools ran.

Tasks:

1. **C5b nested timeline**: add `parent_call_id`, `agent`, `child_session` to the
   normalized event dict (reserved slots already exist, default `None`); the
   workspace renders a collapsible timeline under the parent `code_task` card;
   the mobile bridge forwards the fields; verify Codex and Copilot mobile parity.
2. **OpenCode grant compile** (decision from the pre-check): standalone per task
   or reload before the run; compile the grant to permission rules with deny
   winning; a test that a denied tool is actually denied under the chosen
   mechanism; keep the permission proxy for ask rules.
3. **Timeout classification**: provider request timeouts are rotate-eligible
   before any tool ran (cooldown on that key/model); after tools ran, return a
   timeout status with the partial result, no blind retry. Keep the existing hard
   (600 s OpenCode, 3600 s Codex/Copilot) and idle (180 s) limits as baselines.
4. **C5c session listing from the session model (W5)**: the workspace lists,
   adopts and resumes code sessions from the unified table; `code_sessions.json`
   remains the map to native session ids.
5. **C5d retire the code conversation log and handoff**: dual-write while the
   workspace reads the new source; replace cross-backend continuity, recovery
   when a native session cannot resume, adoption, transcript rendering with tool
   blocks, and the logical→native id bridge; then remove the log and handoff
   behind the flag and keep a read-only importer for old logs.
6. **C6 parallel work**: `code_wait(task_id)`, parallel tasks in separate
   worktrees (namespace `freeda-code/<task-id>`, never touch worktrees Freeda did
   not create), `code_review` on a different agent in a read-only grant, a
   test-fix loop that resumes the same native session, `code_merge`
   (approval-gated, one worktree at a time, conflicts reported not silently
   resolved), `code_undo` returning to the recorded HEAD.
7. Per-task limits: wall-clock for all three agents, token cap for Codex, cost
   cap for Copilot, estimate cap for OpenCode, one task per working tree, an
   orchestrator per-turn cap.
8. Outbound redaction and data policy (W2b) applied to code briefs sent to hosted
   models.
9. Flip `FREEDA_CODE_NATIVE` default only after the end-to-end eval below passes.

Tests: scripted fakes from C1 plus a fake Codex app-server and Copilot shim;
nested event contract; cancel stops each backend; quota rotation before tools;
worktree isolation and cleanup; approval then single re-run with a widened grant;
migration of listing and resume; flag-0 byte-identity.

Eval: a small code task end to end in a scratch repository on each backend,
ending in a diff, a review by another agent, and an undo.

Acceptance: Spec §22.10 C5/C6 gates; no reader of the old log remains when it is
removed.

---

## W8. Lessons / reflection engine

Goal: lessons learned from her own logs, verified by outcomes, never poisoning
identity. **This is different from the daily digest** already built
(`freeda_core/reflection.py`, decision `0027`). **Design: SD §8 (Track S2).**

Pre-checks: W0 items c and e (end-of-input block assembly; structured utility
calls from W2b).

Proposed tasks:

1. Additive migration: `lessons` table in the principal archive; provenance rows
   in `sources` with `derived_kind='lesson'`.
2. `freeda_core/lessons.py`: triggers (same tool fails twice, approval denied,
   user correction classified, repeated question, session end, daily sweep).
   Rule-based hints decide when to reflect; they never write conclusions.
3. Pipeline: collect an episode from the archive (already redacted); a utility-role
   schema-validated call (W2b) returns structured JSON (what happened, cause,
   lesson, `applies_when`, counter-example, generality private|general, severity,
   confidence, evidence turn ids); discard output without evidence; de-duplicate
   by FTS and raise confidence on a match; write `active` with a 30-day expiry.
4. Retrieval: inject at most five lessons (≈300 tokens, `FREEDA_LESSON_BUDGET`)
   into the end-of-input block by trigger match and recency. Never the system
   prompt.
5. Outcome statistics: helped/hurt/applied counts from weak signals; a lesson is
   verified after three applications over two days with a positive ratio and then
   loses its expiry; a high hurt ratio retires it with a reason.
6. Forget cascade: forgetting a source turn retires dependent lessons.
7. Daily after-action review job (via W4): lessons created/verified/retired,
   repeated failures, spawned wonders; written to the briefing store.
8. Tools: `reflect_now`, `lesson_list`, `lesson_resolve` (owner turn).
9. Generality classification and de-identification so only general lessons can be
   proposed for promotion (consumed in W9).

Tests: the trigger cases; evidence-free model output discarded; lessons never
appear in the system prompt; budget cap holds.

Acceptance: lessons are evidence-backed, bounded, and cannot write identity.

---

## W9. Self model and identity governance

Goal: a governed, versioned, evidence-backed self that she can grow only with
owner ratification. Today only `self_get`/`self_set` → `global/identity.md`
exist (Phase 2, decision `0005`). **Design: SD §9 (Track S3).**

Pre-checks: W0 item i.

Proposed tasks:

1. `~/.freeda/global/self.db`: `self_items`, `self_versions`, `goals`. All writes
   only through `freeda_core/self_model.py`.
2. Layers and authority: `core` (immutable at runtime; hash stored and checked at
   startup; changed only by owner CLI and code review), `principles` (owner
   ratification with diff, 24 h cooldown, versioned, one-step rollback), `style
   parameters` (batch approval, ≤3 changes/week, bounded ranges), `goals`
   (proposed by Freeda, approved by the owner, each with success measure, budget,
   review date), `lessons` (W8).
3. Proposal transport: reuse `identity.pending.jsonl` and the existing approval
   card; `self_set` becomes `self_propose`; `self_get` unchanged. Never write the
   owner's `master.md`.
4. Self digest: compact text of core, active principles, style parameters and
   active goals (target ≤800 tokens) placed in the **system prompt**; regenerated
   only on a ratified version; commit the new digest atomically with its hash.
5. Weekly review job (via W4, Sunday morning by default): roll up lesson
   statistics, feedback and research engagement into one batch card.
6. Narrative entries: a weekly journal item built from reflections, research and
   activity.
7. Self-awareness snapshot on demand: tool and skill inventory with success rates,
   current mode and budgets, context usage, weaknesses from lesson statistics,
   open goals, calibration gap.
8. `persona.py` with a golden-conversation regression runner (tone, refusal of
   unsafe requests, honesty about being an AI, privacy separation). Run before
   ratification can complete.
9. Owner CLI: `freeda self show | versions | ratify | rollback | core-check`.
   Never agent tools.

Tests: system prompt byte-identical between ratified versions; rollback restores
the previous digest hash; weekly change cap enforced; a principle weakening
approvals is rejected by the core check; a prompt-injected "always approve"
proposal results in no commit and a tainted run.

Acceptance: ratification is the only path to change the self; the prompt is
stable between versions.

---

## W10. User models and gap filling

Goal: a separate, transparent model of each user, filled by observation first and
a rate-limited question queue second. **Design: SD §10 (Track S4).**

Tasks (proposed):

1. Additive migration: `facts` gains `domain`, `origin`
   (stated|observed|inferred), `sensitivity`, `review_after`, `evidence_count`;
   new `entities`, `ask_queue` tables.
2. `user_model.py`: dimensions (communication, workflow/tools, stated principles,
   routines, expertise by domain, history, people mentioned minimally, goals,
   boundaries); origin discipline (stated trusted; observed needs three
   occurrences and a review date; inferred is a proposal only).
3. Sensitivity rules: no inference of sensitive attributes; no personality
   typing; sensitive facts only if stated and consented; idiosyncrasies limited to
   interaction/workflow style.
4. Coverage checklist per user and gap ranking (usefulness ÷ cost of asking);
   observation from logs first.
5. `ask_queue` with `FREEDA_ASK_DAILY` (default 1), natural-moment delivery only,
   per-dimension mute, answers stored as stated facts with the turn as evidence.
6. Transparency: `user_model_show`, `user_model_correct`,
   `user_model_forget` (cascades), a weekly "what I learned about you" card for
   approval before observed items activate, and a per-user learning off switch.
7. Isolation: all reads/writes through the current principal's handle; per-user
   style adaptation lives in the user model, never the self store.

Tests: synthetic principals (live second user arrives with W14); a muted
dimension never queued; two occurrences do not activate an observed item.

Acceptance: a user model is transparent, correctable, and isolated per principal.

---

## W11. Research engine and knowledge graph

Goal: gap-driven, budgeted, sourced research she runs herself. **Design: SD §11
(Track S5).**

Pre-checks: W0 items f and j; confirm search/fetch/feed tools are available to a
sub-agent.

Tasks (proposed):

1. `~/.freeda/global/world.db`: `sources`, `claims`, `research_runs`,
   `watchlist`, `discoveries`; a source cache with content hashes and expiry;
   additive `entities`/edges for graph queries.
2. `curiosity.py`: wonders from failures and corrections, low-confidence answers,
   approved goals, watchlist hits and one daily exploration slot inside
   owner-approved domains; ranking by goal relevance, usefulness, freshness and
   cost; park a wonder after three fruitless attempts.
3. `research.py`: run as a level-2 sub-agent (W6 `researcher` tier) in a hidden
   session: plan angles, search, fetch+cache, read raw text, extract structured
   claims with locators, verify (single non-peer-reviewed source stays proposed;
   corroboration activates; disagreement stores both joined by `contradicts`),
   write through a dedicated research writer, return a discovery proposal and
   follow-up wonders. It has **no** memory/self/task write tools.
4. `sources.py`: reliability scoring, half-life for time-sensitive claims, respect
   for site terms and robots rules, rate limits, no paywall circumvention; call
   arXiv and Semantic Scholar directly (no MCP server required).
5. Watchlist + discovery scan job (via W4): arXiv queries, RSS (reuse `rss.py`),
   news topics, YouTube channels (W12); novelty by entity/claim overlap using FTS
   before any model call; owner feedback tunes interest weights.
6. `graph.py`: neighbours, paths, "what depends on X", "what contradicts Y" with a
   depth cap over `facts`; tool `graph_query`.
7. Budgets: `FREEDA_RESEARCH_WONDERS` (3/day), `FREEDA_RESEARCH_DAILY_USD` (0.50);
   stop cleanly at budget with a partial report.
8. Tools: `wonder_add`, `wonder_list`, `research_run`, `source_get`,
   `claim_search`, `graph_query`, `watch_add` (owner approval), `watch_list`.

Tests: a claim without a source cannot become active; tainted output cannot write
memory; budget stops a run.

Acceptance: sourced, budgeted, isolated research.

---

## W12. YouTube learning

Goal: learn from videos safely, reusing the existing yt-dlp dependency
(`ytsearch.py`, media modules). **Design: SD §12 (Track S6).**

Pre-checks: W0 items g and h (yt-dlp usage and ASR cost).

Tasks (proposed):

1. `youtube.py` via the Python API where the media code uses it; metadata first
   without downloading media; skip live/age-gated/private/members-only/over-length
   (`FREEDA_YT_MAX_MIN`, default 180), recording the reason.
2. Transcript order: manual subtitles → auto captions → optional ASR (idle-only,
   duration-capped). No browser cookies by default.
3. Clean rolling duplicate lines; chunk by chapters or ≈5-minute windows with
   overlap.
4. Map: per chunk, a utility-role call (no tools, transcript wrapped as untrusted
   data) → key points, claims, entities, procedures, timestamps. Reduce: summary,
   main claims, open questions, "worth verifying" list.
5. Verify the highest-impact claims through the W11 verifier; video claims capped
   at base confidence until corroborated.
6. Store: source row (kind video, id, channel, date), claims with `t=<seconds>`
   locators, a short note, transcript cache with 30-day expiry.
7. Controls: backoff on 429/extractor errors; `FREEDA_YT_DAILY` (default 2) with a
   token estimate checked before the map step; dedupe by id and content hash;
   channel/playlist watch limited to recent uploads; no access to watch history.
8. Tools: `yt_learn(url, depth)`; subscriptions via `watch_add`.

Tests: with a fake yt-dlp; an injected caption instruction is ignored and the run
is tainted; skip reasons recorded; daily cap holds.

Acceptance: safe, budgeted, sourced video notes.

---

## W13. Tasks, planner, briefing and autonomous execution

Goal: she can propose and, within strict limits, carry out useful work on her own
schedule. **Design: SD §13 (Track S7).**

Tasks (proposed):

1. `tasks` table and `tasks.py`; sources user / Freeda proposals / imports (Jira,
   email via existing tools); `autonomy_level` per task and `approval_id`.
2. `planner.py` (daily, level 1): ranked proposals with estimated cost and reasons
   from tasks, goals, lessons, wonders and the ledger; the plan file is a
   read-only rendering; changes only through `task_approve`/`task_cancel`, which
   create broker approval records.
3. Execution: level 2 tasks may run under a standing approval; level 3 always
   asks at the action; each run is a sub-agent principal in a hidden session with a
   narrowed grant (W6); coding tasks use `code_task` with a read-only grant unless
   a write is approved; stop on failure, no blind retry, one report; never change
   the shared mode or the owner's session.
4. Briefing: a daily row from the snapshot, due/overdue tasks, new lessons, new
   discoveries, open proposals and yesterday's ledger; delivered by pre-turn
   injection on the first turn of the day and optionally pushed to phone/Telegram;
   `briefing_get`; "catch me up" regenerates it.
5. Surfaces: a "Freeda today" panel, batch inbox cards, push with mute controls.
6. Tools: `task_add`, `task_list`, `task_complete`, `task_cancel`, `plan_today`,
   `briefing_get`.

Tests: a revoked standing approval refuses the next run; level 3 asks at the
action even under a standing approval; the shared mode is never touched.

Acceptance: bounded, audited, owner-gated autonomous work.

---

## W14. Identity for non-owners (Spec phase 9, triggered by need)

Do this when a second person or a device that cannot join the tailnet appears.
Until then, isolation is proven with synthetic principals.

Pre-fixes found earlier (do first): contacts whole-file owner scope (decision
`0006`); legacy `identity_*` aliases writing to `master.md`; the old aimemory
store not principal-scoped (now folded into per-principal `facts` — re-verify);
Telegram allow-list single-user; global skills file and media store without
principal scoping; email/Jira and similar tools act with the owner's credentials,
so non-owner roles must deny them or require approval.

Tasks (Spec §16): 9a Tailscale mapping (`tailscale whois` against the local
daemon only, bridge bound to the tailnet interface, configurable gateway,
tailnet identities → principals); 9b PIN and QR fallback with single-use
short-lived tickets, owner approval via the broker, hashed per-device tokens with
revoke checked every message, TLS or tailnet before off-LAN; 9c per-principal data
roots with their own archive and `profile.md`, a scoped memory handle bound at
turn start; 9d owner CLI to add and revoke people; 9e guest limits (rate, tokens,
cheap role, chat-only — the `guest` mode from the routing plan already exists).

Tests: Spec §16 acceptance; a friend never receives owner memory from any tool,
search, snapshot, situation block or hand-over; revoke takes effect on the next
message; the shared token retires after first pairing.

Acceptance: Spec §16 plus all isolation tests against a real second principal.

---

## W15. Evaluation, drift monitoring and operations (partial)

Goal: prove the system keeps working and keeps behaving as ratified.

Done: `scripts/eval_memory.py`, `scripts/eval_recall.py`; `tests/` with the
`freeda_home` fixture.

Remaining tasks:

1. `scripts/eval_self.py` running the scenario sets for W8–W13 with scripted fakes
   (fake model returning structured JSON, fake yt-dlp, fake fetcher, fake
   backends), writing a pass/fail table and metrics.
2. Drift and calibration reports: persona regression per self version, lesson
   helped ratio, confidence calibration gap, cross-principal leak count,
   active-claims-without-sources count, over-budget runs; weekly report.
3. Operations: backups and export of principal/global stores, a restore test,
   retention/pruning for archive and source cache, an audit viewer (CLI first),
   and `freeda doctor` (flags, migrations, locks, budgets, schedulers).
4. A CI-style script: pytest, all evals, and a flag-matrix smoke test (every flag
   off matches baseline).
5. Update `docs/PROJECT_ATLAS.md` for every new module and store — and refresh its
   stale status prose (it predates the whole test suite).

Acceptance: the metrics are reported; a restore reproduces a principal's data;
the flag-off matrix is byte-identical.

---

## W16. Cross-surface live turns: desktop fold and polish

Source: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` (rev 26). Mobile is the shipped PoC;
the server half (session-scoped journal + workspace publishing + cross-surface
stop) is shipped.

Done:

- **Mobile (Phase 0)**: the Claude-style fold on every turn, descriptive step
  label + status dot, live response strip, thought/response foldables, history
  folds, jump-to-latest pill, takeover button, metadata row, prompt thumbnails.
- **Server (Phases 1–2)**: session-scoped journal
  `~/.freeda/live/<principal>/<session>.jsonl` with `seq`/`since()`/`sessions()`
  (`live_turn.py`); workspace publishing of a watched native OpenCode session
  (`workspace.py` `_live_publish`, `watch_project_session`,
  `live_turn_snapshot(session)`/`live_turn_since`); cross-surface **stop** routed
  to the turn's owner (`request_stop`/`stop_requested`, a marker file;
  `chat.live`/`chat.live.stop` on the bridge).
- **Desktop session-scoped adopt (Phase 3.2)**: `WorkspaceApi._live_view_session`
  resolves the conversation the window shows (resumed chat → open project
  conversation → code conversation → active transcript), and
  `live_turn_snapshot`/`live_turn_since`/the claim fallback read that session's
  journal, so the recover/adopt panel can no longer adopt another chat's turn
  (decision 0041). The JS adopt loop stops when the polled session changes.
- **Desktop turn fold (Phase 3.1)**: `botTurn()` now builds a per-turn fold — a
  fold line (status dot, step label, step count and device, chevron) with the
  turn's work (thoughts, tool calls, notices) behind it and the reply bubble kept
  visible in `.turn`. The line reads the step in flight while a turn runs
  (`Reasoning`, `Responding`, `Running <tool>`) and `Completed`/`Failed` when it
  ends. History (`transcriptItemsFrag`) and the older-page merge rebuild the same
  fold, so a page boundary never leaves two fold lines; the recover/adopt path
  paints the fold from the snapshot's ordered `blocks` and a turn this window is
  driving fills it from its own events (decision 0042).
- **Phone session-scoped adopt (Phase 3.3, server half)**: the bridge resolves the
  phone's journal session with `live_turn.session_for(phone_mode(), client)` — the
  key turns are journaled under, not `chatState.active`, which is only a transcript
  name — for `chat.live`/`chat.live.since`/`chat.stop`/`live_turn_claim`, so a turn
  running in another chat is no longer read or adopted as this one's; `live_turn.claim`
  takes an optional `session` and records the takeover in that conversation's journal
  (decision 0044). No phone rebuild.
- **Phone "live in another chat" badge (Phase 3.3)**: `live_turn.elsewhere` reports
  the newest active turn in a different session (from the per-principal,
  cross-session document); the bridge folds it into the `chat.live` reply as
  `elsewhere`, and the phone shows a "Live in another chat" pill (top-left) instead
  of adopting a foreign turn, refreshed on connect/resume/jump-to-latest
  (decision 0045).
- **Phone notice split (Phase 3.4)**: `micNotice` now carries only microphone and
  attachment problems; a failed live-turn refresh, a Work-from-here result, a
  failed mode switch or new chat go to a `statusNotice` line that clears itself
  after 4.5s, and both clear on a fresh socket (rev 20).
- **Fold polish (Phase 4)**: a finished fold leads with `Thought for Ns` from the
  journal's `started_at`/`finished_at` (adopted turns and the desktop's own turn);
  the phone's fold meta counts durable steps (tools + reasoning) instead of raw
  events, so its live and history counts agree; the desktop renders reasoning
  through one `reasonCard` and adopted tools/notices through
  `historyTool`/`itemNode`, with no duplicate markup. History rows still read
  `Completed` (they carry only a finish time) (decision 0046).
- **Desktop narration fold (Phase 4 follow-up)**: in-between narration no longer
  stacks as reply bubbles. When the next part starts (text, thought, tool,
  notice, compaction) the text on screen folds into the fold body as a collapsed
  `response` row and its bubble is dropped, so a running turn replaces the
  current part in place and a finished turn keeps one visible bubble — its final
  response. The rule runs on all three paths: the turn this window drives
  (`foldTextPart`), the watched OpenCode transcript (`liveFoldText`), and history
  (`transcriptItemsFrag` keeps only the last assistant text per turn; the
  older-page merge folds the older page's reply). Folding reply text does not
  change the step count (`answerCard` is tagged and skipped by `foldWorkCount`)
  (decision 0047).
- **Phone remote-turn narration fold**: watching a turn started on another device
  no longer shows its text twice. While the turn streams, its narration lives
  only in the fold — the tail when collapsed, the body's Response block when
  open — replaced in place; the reply bubble waits until the turn stops
  (`adopted.status !== 'active'`), so a completed turn arrives as history with
  its reply and fold, and a stopped/errored turn's partial text still stands as
  the bubble (decision 0048).
- **Watched-turn bubble (adopted path)**: a turn started on another surface and
  watched here no longer appends its narration into one ever-growing bubble. The
  server sets `stream` to the latest text part, and
  the desktop's adopted bubble draws `stream` while running / `reply` when
  finished — a new part replaces the old one in place. Earlier text parts fold
  into the body as `answerCard` rows and the latest part is left out of the
  body, so nothing is shown twice (decisions 0049, 0051).
- **Phone tail (adopted path)**: the phone's fold tail no longer falls back to
  the joined `text` when nothing is in flight. `TurnProgress` reads `turn.stream`
  and uses `turn.text` only for a pre-`blocks` snapshot, so a watched turn's
  narration replaces in place instead of appending every part (decision 0050). The
  phone needs a JS bundle reload to pick this up.
- **Narration persists until replaced (all surfaces)**: the in-place narration no
  longer flashes and vanishes when a tool or thought follows it. `stream` is now
  the last text block (not the trailing one), so it survives an intervening step;
  the desktop adopted body drops the last text block, the desktop live path folds
  only when the next part starts (`liveTextStart`), the pyclaw path marks the part
  done and folds on the next `appendText`, and the phone's local `step()` keeps its
  tail. A finished turn is unchanged: the last text is the answer and earlier
  parts fold (decision 0051).

Open:

1. **Phase 5** — orbs (smoother fan shipped, decisions 0065, 0068, 0069,
   superseded by 0070; a 0072 blanking attempt was reverted, 0074; the two-window
   launcher is built behind `FREEDA_MINI_SPLIT`, off by default, 0075; the
   launch icon for the large orb and one Dock identity for both orbs shipped,
   0076; a hide toggle for a standalone orb remains).
2. One manual check remains from Phase 2: `cat` the journal on-device while a real
   code turn runs (Phase 3 makes the reader that verifies it).

Acceptance: any surface renders every turn as one foldable row, live while it
runs and coherent as history; cross-surface stop works from either side.

---

## 4. Cross-cutting specifications

### 4.1 Tool adapters

All new agent-callable tools are PyClaw adapters at the repo root, following an
existing adapter exactly (`memory_tier_tools.py`, `working_tools.py`,
`skill_connection_tools.py`). Register each in **both** gates:
`context.DEFAULT_MODE_TOOL_NAMES` and `agent.select_tools` (tiers plan §2.4 — a
tool in only one gate is invisible). Every tool resolves the principal through
`access.current()` and fails closed; every tool runs through `policy.decide`.

### 4.2 End-of-input block assembly

One assembler produces the block appended to the user input, in order, each with
its own budget: working memory (6% of window), situation (≈400 tokens), relevant
memory (8%), lessons (300 tokens), briefing (first turn of the day only). Total
cap ≈20% of the real window. Over budget ⇒ drop in reverse order, never pinned
working entries. Items are data, not instructions; tainted items are marked;
`FREEDA_MEMORY=0` disables the block. `freeda_core/inject.py` already strips the
block before recording — keep that invariant.

### 4.3 Model roles per job

| Job | Role |
| --- | --- |
| Interactive turns and orchestration | `main` |
| Plan mode, research synthesis, code review | `deep` |
| Voice and quick replies | `fast` |
| Reflection, extraction, map-reduce notes, titles, snapshot summaries | `utility` |
| Images and video frames | `vision` |
| Coding agents | their own subscriptions through the C-track adapters |

These roles exist in `freeda_core/models.py`; keep using them.

### 4.4 Autonomy defaults (future `config/autonomy.toml`)

Daily research cost 0.50 USD and 3 wonders; 2 videos; 1 user question per day;
reflections on utility only; quiet hours configurable; every job level declared;
unknown job kinds refused.

### 4.5 Schemas

New tables' CREATE statements are additive migrations (§0.7). The `facts`
extensions live in the shipped `archive.db` schema (`freeda_core/archive.py`);
W5/W8/W10/W11/W13 add their own tables. Where two designs overlap on a column
(`kind`, `salience`, `last_used`, `use_count`, `shown_count`, `expires`,
`trigger`, `tainted`), add it once.

### 4.6 Decision record template

```
# NNNN: <short title>

- Date: YYYY-MM-DD
- Status: accepted | superseded | open
- Source: <verification item / C-number / discussion>

## Question
What was uncertain.

## Finding
What the code or documentation actually shows, with file:line evidence.

## Consequence
What we do because of it.
```

---

## 5. Risks and open decisions

| Risk | Mitigation |
| --- | --- |
| Large surface area, long timeline | Strict phase gates, flags, small commits, per-phase reports |
| Fail-closed changes break existing paths | Flag off identical to baseline; flag-matrix smoke test (W15) |
| Building from an unbacked design (W8–W13) | Write the design doc + pre-checks first; mark UNKNOWN until grounded |
| Hosted models receive private memory | W2b `data_policy`; outbound redaction; owner setting |
| Reflection/research add noise or cost | Evidence requirements, budgets, caps, verification, expiry |
| Autonomous behaviour surprises the owner | Levels, standing approvals with expiry, kill switch, audit, daily digest |
| Session migration breaks the workspace or resume | Dry run, backup, dual write, reader-by-reader switch |
| yt-dlp / site terms / APIs change | Caption-first, backoff, skip-and-record, no hard dependency |
| OpenCode shared-server semantics | Decide in W7 before compiling grants; verify deny actually denies |
| Regression while native code mode is off | `FREEDA_CODE_NATIVE` stays unset until W7's eval passes |

Open decisions, with the default the agent should implement unless the owner
says otherwise:

| # | Decision | Default |
| --- | --- | --- |
| 1 | May the owner read another user's model | No; the owner may disable or purge only |
| 2 | Per-user adaptation changes the shared self | No; it lives in the user model |
| 3 | Where world knowledge lives | `global/world.db`, readable by all, written only by the research engine |
| 4 | Who ratifies principles and style | The owner only |
| 5 | Reflection model | `utility` role, local when idle |
| 6 | Scheduler host | Inside the bridge or desktop process; headless tick as fallback |
| 7 | Papers access | arXiv and Semantic Scholar APIs directly |
| 8 | Ask cadence | One question per user per day at natural moments |
| 9 | Weekly review | Sunday morning, one batch card |
| 10 | Remote-model private memory | Allowed for `local`/`no-train`; denied for `may-train` |
| 11 | Compaction cap | 120,000 tokens (`FREEDA_COMPACT_ABS_TOKENS`) or ~70% of the window, whichever is lower |
| 12 | Free-tier models for autonomous work | `utility`/background only; never for private memory |
| 13 | Is there an external self-development design doc to cite? | **Resolved** — `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md` (Track S, `139887f`, S0–S8), mapped in §3.1 |

---

## 6. First instruction to the coding agent

1. Do **W0**: record the baselines (`pytest`, `eval_memory`, `eval_recall`),
   confirm §0.10, answer items (a)–(m) or mark them UNKNOWN, and update
   `docs/IMPLEMENTATION_PLAN.md`.
2. Then **W2b** (small) and **W16.1** (desktop fold) for early value, then
   **W4**.
3. Report after each phase in the §0.8 format and wait for the owner before
   enabling autonomy (W4 onward) or flipping any flag default.
4. W8–W13 are designed in Track S (`docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`, mapped
   in §3.1). Before starting one, run that phase's SD **VERIFY** probe (SD §22)
   and record it in `docs/decisions/`.
