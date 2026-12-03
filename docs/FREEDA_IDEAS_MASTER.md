# Freeda Ideas Master: Reflection, Daily Rhythm, Curiosity, Autonomy and Self-Repair

Idea amalgamation document, not an implementation plan.
Date: 2026-11-27
Status: collected for later analysis. Nothing here is approved or scheduled.

---

## 0. What this document is

Eight proposals from another agent describe how Freeda could move from an assistant that answers to an assistant that remembers, reflects, learns, plans and looks after itself. They overlap heavily, use slightly different names for the same thing, and were written without full knowledge of the repository.

This document:

1. Collects every distinct idea once, under a stable id (I-01 to I-25).
2. For each idea, records what it is, what it aims to change, what Freeda would be able to do and look like, and what using it would feel like.
3. Notes where the repository already has part of it, and where the existing plan (`docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`, "Track S") already covers or corrects it.
4. Lists cross-cutting themes, conflicts and open questions to resolve when we analyse it.

It deliberately keeps the original agent's ambition and examples. Code sketches from the sources are summarised, not copied, because several of their signatures and file locations do not match the repo (see section 9).

### 0.1 Source material

| Ref | Source | Core proposal |
| --- | --- | --- |
| S-A | "Four layers of a reflective agent" | Episodic log, reflective log, rules, triggers; `self_reflect`, `day_recall`, prompt injection, session-end reflection, weekly identity audit, "Today's Context" |
| S-B | "Cora's Reflection Engine" | `reflection_store`, `reflection_tools`, `reflector`, `identity_guard`; lifecycle, promotion, blocklist, append-only audit |
| S-C | "Daily scheduled reflection" | Wall-clock trigger via `launchd`, `freeda reflect --inject`, daily briefing file, Sunday weekly audit |
| S-D | "Task store, planner, executor" | `tasks`, `daily_planner`, `autonomous_executor`; propose, approve, execute with budget and mode lock |
| S-E | "Knowledge graph of self and world" | `self_graph`, curiosity engine with wonders, research pipeline (papers, news, deep reads), self-model node and edges |
| S-F | "Self-repair suite" | `self_inspect`, `self_debug`, `self_config`, `self_diagnose` |
| S-G | "Scheduled self-introspection" | `introspection.py`: daily health check and Sunday retro, `launchd`, report injected into the prompt |
| S-H | Inline message: "Novelty extraction" | "New Discoveries" in the daily report, `query_recent` on the graph, contradiction flags, weekly discovery themes that propose skills and identity rules |

### 0.2 Grounding: what already exists

Checked against the main checkout on `feat/unified-ui-ux-improvements`:

| Piece the ideas assume | In the repo today |
| --- | --- |
| Daily reflection | Built. `freeda_core/reflection.py` plus `reflection_tools.py` (`reflection_run`, `reflection_get`), owner-only, one file per local day under `principals/<p>/reflections/`, grounded in the archive, git log, media history, memory and the working notebook (commit `31be0cf`). |
| Human approval broker | Built. `approvals.py`, with a workspace approval card, extra option buttons, a timeout, and deny when no UI is attached. |
| Procedural memory (skills) | Built. `skill_tools.py`: a reviewed catalog; `skill_add` asks before writing, with draft and activate states. |
| Identity and self | Built. The owner profile lives in `master.md`; Freeda's self is in `global/identity.md` behind `self_get` and `self_set`, with the `identity.pending.jsonl` proposal flow (decision 0005). |
| Memory tiers | Planned and partly built. `docs/FREEDA_MEMORY_TIERS.md`, `memory_tier_tools.py`, `freeda_core/working.py`, `recall.py`, `consolidate.py`. |
| Session summaries | Built. `session_summary_prompt.py` and `freeda_sessions.py` (index, titles, usage). |
| Status and health | Partial. `freeda status` checks the backend, `list_all_tools` exists, and the workspace shows context and usage metrics. There is no unified self-diagnosis. |
| News ingestion | Partial. `news_widget.py` and `rss.py` fetch headlines; nothing is written into knowledge. |
| Scheduler | Missing. Track S phase S0 plans one in process (`freeda_core/scheduler.py`). |
| Lessons, tasks, planner, curiosity, research, knowledge graph, self-model | Missing. All are specified in Track S (S2 to S7), with corrections to these drafts. |
| `introspection.py`, `self_graph.py`, `reflection_store.py`, `identity_guard.py`, `self_inspect/debug/config.py` | Do not exist. These are the drafts' file names, not the repo's. |

Status legend used below: **Built**, **Partial**, **Planned (Track S, phase)**, **New** (not in any plan yet).

---

## 1. The vision in one paragraph

Freeda wakes each morning already knowing what happened yesterday, what she got wrong, what she learned, what is new in the world she cares about, how healthy her own systems are, and what is worth doing today. She tells you in a sentence or two, proposes a short plan with a cost, and does only what you approve. When she fails she notices, writes herself a lesson backed by evidence, and stops making that mistake. When she does not know something that matters, she goes and finds out, with sources, and files it in a map of what she knows. Once a week she looks back, sees patterns, and proposes changes to her own skills and principles, which only you can ratify. She can inspect, debug and explain herself. The source agent's phrase for this is "a mind with a daily rhythm" rather than "a memory system".

---

## 2. Idea index

| Id | Idea | Pillar | What it changes | Sources | Status |
| --- | --- | --- | --- | --- | --- |
| I-01 | Turn-level self-reflection (`self_reflect`) | Learn | Mistakes become written lessons in the moment | S-A, S-B | Planned (S2) |
| I-02 | Lessons store with lifecycle | Learn | Lessons get ids, severity, tags, and a status (active, resolved or promoted) | S-B | Planned (S2), corrected |
| I-03 | Session-end background reflector | Learn | Reflection happens even when she forgets to | S-A, S-B | Planned (S2), corrected |
| I-04 | Lessons visible on the next turn | Learn | Learned rules actually change behaviour | S-A, S-B | Planned (S2), corrected |
| I-05 | "What have you learned?" review | Learn | You can audit her track record | S-B | Planned (S2/S3) |
| I-06 | Day recall, "catch me up" | Rhythm | Natural answer to "what was I doing yesterday?" | S-A | Partial (`reflection_get`) |
| I-07 | Wall-clock daily rhythm (scheduler) | Rhythm | Reflection no longer depends on a session ending | S-C, S-G | Planned (S0), corrected |
| I-08 | Morning briefing, "Today's Context" | Rhythm | She opens the day proactively | S-A, S-C | Planned (S7, 13.1) |
| I-09 | Weekly audit and retro | Rhythm | Patterns across a week become proposals | S-A, S-B, S-C, S-G | Planned (S3) |
| I-10 | Governed self-authorship (identity amendments) | Self | She can propose changes to who she is; only you ratify | S-A, S-B | Planned (S3), corrected |
| I-11 | Dangerous-rule guard | Self | Unsafe self-rules are rejected before you see them | S-B | Planned (S3, as an extra check) |
| I-12 | Self-model ("self:identity" with edges) | Self | She knows what she has learned, mastered and struggles with | S-E | Planned (S3/S5) |
| I-13 | Knowledge graph of self and world | Know | Structured, traversable knowledge, not just vectors | S-E, S-H | Planned (S5), corrected |
| I-14 | Curiosity engine (wonders) | Know | Gaps become research questions, gap-driven only | S-E | Planned (S5) |
| I-15 | Research pipeline (papers, web, news, deep reads) | Know | She fills gaps herself, with sources | S-E | Planned (S5, S6) |
| I-16 | Novelty extraction, "New Discoveries" | Know | Each day's learning is surfaced, not buried | S-H | Partial in plan (S5, 11.4); report wiring New |
| I-17 | Contradiction flags | Know | Changed beliefs are visible and explained | S-E, S-H | Planned (S5) |
| I-18 | Discovery themes, turning research into policy | Know + Self | Weekly themes propose skills and principles | S-H | New |
| I-19 | Task store | Act | One inbox for work from you, her, Jira and email | S-D | Planned (S7), corrected |
| I-20 | Daily planner | Act | A ranked, costed agenda each morning | S-D | Planned (S7), corrected |
| I-21 | Autonomous executor ("chief of staff") | Act | She does approved work on her own, within budget | S-D | Planned (S7), corrected |
| I-22 | Self-inspection and self-diagnosis | Care | "Are you okay?" gets a real answer | S-F | New (partial ingredients) |
| I-23 | Self-debugging from logs | Care | Failures get a cause and a fix, not just "Error" | S-F | New |
| I-24 | Self-configuration proposals | Care | She can read her settings and propose changes | S-F | New |
| I-25 | Scheduled health introspection (daily and weekly) | Care + Rhythm | Daily health and weekly pattern report | S-G, S-H | New (health); retro Planned (S3) |

Pillars: **Learn** (lessons), **Rhythm** (time-driven behaviour), **Self** (identity and self-model), **Know** (world knowledge and curiosity), **Act** (tasks and autonomy), **Care** (self-maintenance).

---

## 3. Pillar: Learn — turning mistakes into lessons

### I-01 Turn-level self-reflection

- **What it is.** A tool Freeda calls during a turn when she makes a mistake, is corrected, or finishes a hard task. She records what happened, the rule to remember, and a severity (minor or major).
- **What it aims to change.** Today a correction lives only in that transcript. Next week she can repeat the same mistake. This makes the lesson a first-class object.
- **What Freeda becomes.** An assistant that admits a mistake in the moment and visibly commits to a rule: "Noted. I'll pin `mcp<2` before installing jcode from now on."
- **Experience.** You say "no, that's the wrong Jira project". She replies with the right answer, and a small "lesson saved" chip appears under the message. You can open it, edit it or discard it.
- **Status and grounding.** Planned in S2. The plan has a utility-role model produce candidate lessons with evidence turn ids, rather than the model writing free text unprompted.
- **Watch-outs.** Over-reflection produces noise. Lessons need evidence and must be verified by later outcomes before they count.

### I-02 Lessons store with lifecycle

- **What it is.** A structured log of lessons, each with an id, timestamp, context, lesson, severity, tags, mode and status (active, resolved or promoted). Records are append-only; status changes do not delete history.
- **What it aims to change.** Lessons become auditable and countable: how many times was she corrected about JQL this week?
- **What Freeda becomes.** An agent with a track record she can cite.
- **Experience.** A "Lessons" tab in the workspace's memory area shows a list filtered by tag and status, with a "why" link back to the turn that taught it.
- **Status and grounding.** Planned in S2 as a `lessons` table inside the per-principal `archive.db`, not `freeda_reflections.jsonl`. This keeps redaction, provenance and the forget cascade (correction 1).
- **Watch-outs.** Lessons from one user must not leak into another's context (correction 11).

### I-03 Session-end background reflector

- **What it is.** When a session ends or goes idle, a background job scans the transcript for corrections and tool failures and writes candidate lessons.
- **What it aims to change.** It catches the lessons she did not think to record in the moment.
- **What Freeda becomes.** Someone who thinks about the day after the conversation is over.
- **Experience.** Invisible at the time. The next morning you see "2 lessons from yesterday's session about the jcode install."
- **Status and grounding.** Planned in S2. The draft's regex triggers ("no,", "wrong") and its template lesson are replaced: rules decide when to reflect, and a model decides what was learned, with evidence (correction 4).
- **Watch-outs.** Closing the laptop never "ends" a session. That is why I-07 exists.

### I-04 Lessons visible on the next turn

- **What it is.** The most relevant recent lessons are placed in Freeda's context on later turns.
- **What it aims to change.** Without this, a lesson is a diary entry. With it, behaviour changes.
- **What Freeda becomes.** Her behaviour visibly improves: "Last time I reviewed a PR in this repo I missed the OIDC check. I'll check that first."
- **Experience.** She references past lessons naturally and sparingly, only when relevant.
- **Status and grounding.** Planned in S2. The drafts inject into the system prompt; the plan puts lessons in the end-of-input memory block to keep the system prompt stable and cacheable (correction 3).
- **Watch-outs.** Retrieval must be relevant, not "the last five lessons". Stale lessons expire.

### I-05 "What have you learned?" review

- **What it is.** A tool and a view that lists recent lessons with context and severity.
- **What it aims to change.** It makes her learning inspectable and correctable by you.
- **Experience.** You ask "what have you learned this week?" and get a short, grouped answer: "Mostly about MCP versions and Jira projects. Three lessons, one I'd like to make permanent."
- **Status and grounding.** Planned (S2/S3). It sits naturally next to `reflection_get`.

---

## 4. Pillar: Rhythm — living on a daily and weekly clock

### I-06 Day recall, "catch me up"

- **What it is.** A natural-language answer to "what was I doing yesterday?", built from session summaries, reflections and open items.
- **What it aims to change.** Context recovery after a break takes one question instead of scrolling.
- **What Freeda becomes.** A colleague who remembers yesterday.
- **Experience.** "Yesterday you fixed the jcode install, reviewed PR 93 and checked October's M-Pesa spend. Still open: the aimemory DB question."
- **Status and grounding.** Partial. `reflection_get yesterday` already returns a grounded daily summary. What's missing is a conversational "catch me up" that merges it with open tasks and lessons (S7 briefing).

### I-07 Wall-clock daily rhythm

- **What it is.** Reflection, introspection, planning and discovery run on a schedule (for example 08:00 daily, Sunday evening weekly), not only on session events. The drafts use macOS `launchd` and a `freeda reflect` CLI command.
- **What it aims to change.** It closes the blind spot where a session never formally ends, and keeps 2 a.m. Telegram sessions from triggering a reflection at 2 a.m.
- **What Freeda becomes.** An assistant with a daily rhythm, as the source agent describes her.
- **Experience.** Your Mac wakes at 8; by the time you open Freeda, her day is prepared.
- **Status and grounding.** Planned in S0 as an in-process scheduler with a jobs table, catch-up, locks, budgets and a kill switch. The draft's `launchd` job cannot show approval cards, so in the plan jobs never ask; they only propose (correction 8). `launchd` could still wake the bridge, which then runs due jobs.
- **Open idea.** A `freeda jobs` / `freeda reflect` CLI as a manual trigger and a status view is still attractive.

### I-08 Morning briefing, "Today's Context"

- **What it is.** A short generated digest covering yesterday's activity, new lessons, new discoveries, health, open proposals, and today's tasks and scheduled items.
- **What it aims to change.** Freeda speaks first. She knows before she is asked.
- **What Freeda becomes.** A chief of staff at 9 a.m.
- **What it would look like.**
  - On the desktop orb, a soft "morning" pulse and a briefing card on first open.
  - In the workspace, a pinned "Today" card at the top of the thread.
  - On mobile, an optional push at a configured time.
  - In the mini orb, a dot badge until it is read.
- **Experience.** You type "what's up?" and she answers: "Good morning. Yesterday you fixed jcode and reviewed PR 93. I learned to pin `mcp<2`. Two things are still open. Want me to catch you up?"
- **Status and grounding.** Planned in S7 (13.1). The briefing is delivered as end-of-input context on the first turn of the day, not in the system prompt.

### I-09 Weekly audit and retrospective

- **What it is.** Once a week she rolls up lessons, failures, discoveries and usage, groups them by theme, and proposes changes: promote a lesson, create a skill, drop a stale rule.
- **What it aims to change.** It turns one-off lessons into durable improvements.
- **What Freeda becomes.** Someone who grows week over week, not just day over day.
- **Experience.** Sunday evening: "This week I was corrected three times about JQL project keys. Should I make 'use GTV-INFRA, not GTV' a permanent rule?" [Approve] [Keep as lesson]
- **Status and grounding.** Planned in S3 (weekly review and narrative). The drafts use "3+ reflections with the same tag" as the promotion signal. The plan adds outcome statistics and generality checks.

---

## 5. Pillar: Self — identity, self-authorship and self-model

### I-10 Governed self-authorship

- **What it is.** Freeda can propose amendments to her own rules and principles. Only you can ratify them, through an approval card. The source agent frames the identity as "the constitution, and only you ratify amendments".
- **What it aims to change.** It lets her evolve her character and working rules from experience without unbounded self-modification.
- **What Freeda becomes.** An agent whose identity is partly self-authored, visibly versioned and reversible.
- **Experience.** An approval card titled "Learn a new principle?" shows the rule, the evidence (links to the turns), and a diff against her current identity, with Approve, Keep as lesson, and Never suggest again. A history view shows every amendment, and you can roll back.
- **Status and grounding.** Planned in S3. The drafts append to `freeda_identity.md`, which is now the owner's profile. Freeda's own self lives in `global/identity.md` and `self.db` through the existing `identity.pending.jsonl` flow (correction 2). The plan adds layers: an immutable core, owner-ratified principles, batch-approved style, and auto-expiring lessons.

### I-11 Dangerous-rule guard

- **What it is.** A filter that rejects self-rules such as "always approve", "never ask" or "bypass safety" before they ever reach you.
- **What it aims to change.** It prevents identity poisoning, including from prompt-injected content.
- **Experience.** None in normal use. In the audit log, you see "Rejected proposal: matched 'never ask'."
- **Status and grounding.** Kept in the plan only as a cheap extra check. Rewording bypasses blocklists, so the real gate is the authority model, cooldowns, rollback and persona regression tests (correction 5).

### I-12 Self-model

- **What it is.** A structured representation of Freeda herself: version, skill count, active lessons, graph size, current focus. It has edges to what she has `LEARNED`, `MASTERED`, `STRUGGLES_WITH` and is `INTERESTED_IN`.
- **What it aims to change.** It gives honest, evidence-backed self-awareness: what she can do, how reliably, and what she does not know.
- **What Freeda becomes.** She can answer "what are you struggling with?" from data: "Jira JQL queries fail 30% of the time; MCP tooling is my weakest area this month."
- **What it would look like.** A "Self" panel in the workspace, with:
  - strengths and struggles as bars;
  - interests as tags;
  - a timeline of ratified changes.
- **Status and grounding.** Planned across S3 (self store and digest) and S5 (entities and edges). Only the reflection and governance path may edit self properties; research may only link to them.

---

## 6. Pillar: Know — curiosity, research, the knowledge graph and novelty

### I-13 Knowledge graph of self and world

- **What it is.** Typed entities, such as `person:fred`, `project:freeda`, `concept:mcp`, `paper:…`, `news:…`, `tool:jcode` and `self:identity`, joined by typed edges: `WORKS_ON`, `REQUIRES`, `LEARNED`, `CONTRADICTS`, `INFLUENCES`.
- **What it aims to change.** Vector memory is good at "similar to X" but poor at "how does X connect to Y?". A graph answers "why does jcode keep breaking?" by traversal.
- **What Freeda becomes.** She answers from accumulated, structured knowledge, with sources, instead of searching the web again.
- **What it would look like.** A graph view, which fits naturally with the website's memory/forget graph demo:
  - nodes coloured by type;
  - a tap shows sources and confidence;
  - "forget" cascades through the graph.
- **Status and grounding.** Planned in S5. The draft proposes a separate SQLite graph DB (via `knowledge-graph-rdbms`) and an MCP server. The plan instead extends the existing `facts` table with an `entities` table and uses recursive SQL, so the forget cascade and provenance stay in one place (correction 9). There are three stores: per-user knowledge (private), `world.db` (sourced public claims) and `self.db` (correction 10).

### I-14 Curiosity engine (wonders)

- **What it is.** A "wonder" is a structured gap in knowledge with one of four types:
  - **unknown:** no nodes;
  - **uncertain:** low confidence;
  - **contradictory:** sources disagree;
  - **incomplete:** missing dependencies.

  The loop runs: action → delta → wonder → research → integrate → decompose into sub-concepts.
- **What it aims to change.** Learning becomes self-directed but bounded, triggered only by real gaps.
- **Activation rule.** A wonder is created only when a tool fails twice, the user corrects her, she says "I don't know", or the weekly audit finds a gap. She never researches at random.
- **What Freeda becomes.** Curious in a disciplined way: "I didn't know why jcode broke. I looked into it overnight."
- **Experience.** An "Open questions" list she maintains. You can upvote a question ("yes, find out") or dismiss it.
- **Status and grounding.** Planned in S5, plus 11.6 "curiosity about herself", where her own failure statistics create wonders about her weak areas.

### I-15 Research pipeline

- **What it is.** It fills a wonder from several sources:
  - **Academic.** Semantic Scholar and arXiv, via a scholar search MCP.
  - **Web and news.** RSS, HN, Reddit and NewsAPI.
  - **Deep reads.** Fetch the raw PDF or HTML, read the raw text rather than a summary, and extract the innovation, method and limitations.
  - **Local news.** Extend `news_widget.py` and `rss.py` to write `news:` nodes.
  - **YouTube**, in the plan.

  Before researching, she checks the graph first so she does not re-research what she knows.
- **What it aims to change.** Research results become durable knowledge, with sources, linked to why she looked.
- **What Freeda becomes.** A research assistant who reads papers for you and remembers them.
- **Experience.** "What do you know about Kenya's AI policy?" gets an answer from news nodes she gathered herself, with dates and links.
- **Status and grounding.** Planned in S5 (and S6 for YouTube). Research runs as a budgeted, read-only sub-agent. Fetched content is untrusted and taints the run, so it can only propose, not commit. There is a cap, for example 3 deep wonders per day.

### I-16 Novelty extraction, "New Discoveries"

- **What it is.** The source agent calls this "the missing link". The daily report gains a "New Discoveries" section built from graph nodes added in the last 24 hours with `LEARNED`, `DISCOVERED` or `CONTRADICTS` edges from `self:identity`, capped at around 5, each with a one-line summary.
- **What it aims to change.** Research that lands in the graph and is never mentioned is effectively wasted. This makes learning visible and usable the next morning, so she "knows she learned".
- **What Freeda becomes.** She has a ready answer to "what's new?":

  > "Three things this morning. My old jcode notes were wrong: MCP v2 renamed FastMCP, which is why jcode kept breaking. I found the Communications Authority's new AI guidelines for banking, relevant to the SACCO pitch. And Token Harbor has a new free model with a 2M context window that we could test for Work mode."

- **What it would look like.**
  - A "New today" strip in the briefing card, with one row per discovery: type icon, title, a one-line "why it matters to you", and source.
  - Discoveries that contradict existing knowledge get an amber badge.
  - On the orb, a subtle sparkle when there is something new.
- **Status and grounding.** S5 (11.4) plans watchlists and a novelty scan that produces discovery proposals in the digest. What's new here is the explicit wiring of "recent learnings since yesterday" into the daily report, and the conversational "What's new?" behaviour. The draft's `query_recent(since, edge_types, limit)` would become a query over `facts`/`entities` in `world.db` and the self store.
- **Watch-outs.**
  - Rank discoveries by relevance to you (projects, goals, interests), not just recency.
  - Each discovery must cite a source.
  - Your reactions (keep, ignore, more like this) tune interest weights.

### I-17 Contradiction flags

- **What it is.** When a new source disagrees with existing knowledge, both claims are kept, joined by a `CONTRADICTS` edge, and the conflict is flagged ⚠️ in the report.
- **What it aims to change.** Belief changes are explicit and explained, not silent overwrites. The graph holds uncertainty.
- **What Freeda becomes.** Intellectually honest: "I used to think FastMCP was the right import path. A newer source says it was renamed in mcp 2.x. I now trust the newer one, and here's why."
- **Experience.** You can view a contradiction side by side and pick which source to trust. That choice tunes source reliability.
- **Status and grounding.** Planned in S5 (acceptance: contradicting sources create two claims joined by `contradicts`). Surfacing contradictions in the daily report is part of I-16.

### I-18 Discovery themes: turning research into policy

- **What it is.** The weekly retro looks for themes across discoveries, not just a list. For example, 5 MCP-related concepts researched in one week become a theme, "The MCP ecosystem shift", with a narrative and suggested actions:
  - create a skill (`pin-mcp-v1`: verify the MCP version before installing any MCP tool);
  - add a principle ("Before installing any MCP tool, check its mcp version").
- **What it aims to change.** It closes the loop from research to self-authorship: discovery becomes policy, policy becomes behaviour.
- **What Freeda becomes.** "A different agent next week", in ways you approved.
- **Experience.** A weekly theme card with a short narrative, the contributing discoveries, and action buttons: [Create skill draft] [Propose principle] [Dismiss]. "Create skill draft" uses the existing `skill_add` approval flow.
- **Status and grounding.** New as a combination. It builds on S3 (weekly review), S5 (discoveries) and the built `skill_tools.py` draft/activate flow.

### 6.1 The complete loop (from S-H)

```mermaid
flowchart TD
    A[Gap detected<br/>failure · correction · 'I don't know' · weekly audit] --> B[Wonder created]
    B --> C[Research run<br/>papers · web · news · video]
    C --> D[Sourced claims & entities<br/>knowledge graph]
    D --> E[Daily report: New Discoveries<br/>+ contradiction flags]
    E --> F[Morning briefing / first turn of the day]
    F --> G[She references it naturally in conversation]
    D --> H[Weekly retro: discovery themes]
    H --> I[Proposals: new skill · new principle]
    I --> J{Owner approves?}
    J -- yes --> K[Skill activated / identity amended]
    J -- no --> L[Kept as lesson or dismissed]
    K --> M[Behaviour changes on future turns]
    M --> A
```

---

## 7. Pillar: Act — tasks, planning and autonomous execution

### I-19 Task store

- **What it is.** A unified store of things that need doing, with:
  - **sources:** user, Freeda, Jira or email;
  - **fields:** title, mode, priority, due date, context, action hint, approval requirement, and an optional link to the lesson that spawned it.

  Tools: add, list, complete and cancel. Freeda-originated tasks need your approval.
- **What it aims to change.** "Things to do" stop being scattered across chats, Jira, WhatsApp and memory.
- **What Freeda becomes.** Someone who tracks follow-ups: "You said you'd back up the aimemory DB five days ago. Still want to?"
- **Experience.** A Tasks panel in the workspace, with a mobile mirror. Items she proposed carry a "suggested by Freeda" tag and a reason.
- **Status and grounding.** Planned in S7 as a `tasks` table, not `freeda_tasks.jsonl` (correction 1).

### I-20 Daily planner

- **What it is.** Each morning, after reflection, she generates a ranked agenda with:
  - Priority 1 and Priority 2 items;
  - "Proposed by Freeda", each linked to its reason;
  - Deferred items;
  - an estimated token and dollar cost per group.
- **What it aims to change.** The day starts with a plan instead of a blank chat. The source agent notes that this alone is useful even if you run every task by hand.
- **Experience.** "Overnight I proposed five tasks for today. Two are routine. Total estimated cost is $0.06. Want to review?" → "Approve PR 93 and the jcode check, skip the supplier chase."
- **Status and grounding.** Planned in S7. The draft lets you pre-approve a task by ticking a markdown checkbox. The plan makes the file a read-only view, with approvals as broker records that have a scope, budget and expiry. Anything that can write a file, including injected content, could otherwise approve work (correction 6).

### I-21 Autonomous executor, "chief of staff"

- **What it is.** A runner that executes approved plan items, then reports.
- **Rules.**
  - Default deny.
  - Mode-locked per task.
  - A daily cost cap (for example $0.50).
  - Stop on first failure.
  - Every external write (email, Jira, exec) still needs per-action approval, even inside a pre-approved task.
- **What it aims to change.** It turns her from a planner into a doer, safely. The source agent frames it as: "she proposes the plan, you approve it, she executes with a budget and a mode lock, and every external write still asks."
- **What Freeda becomes.** A competent chief of staff who brings the agenda, adjusts it with you, executes, and posts a noon summary.
- **Experience.**
  - Quiet progress chips on the orb or workspace: "2 of 3 done".
  - A summary card at the end: what ran, cost, results, and anything that needs you.
- **Status and grounding.** Planned in S7. The draft switches the global mode and calls `assistant.ask()`. The plan runs each task as a sub-agent principal in a hidden session with a narrowed grant, and never touches the shared, per-device mode (correction 7). The plan uses autonomy levels:
  - **Level 2** (read-only work) can run under a standing approval.
  - **Level 3** (side effects) always asks at the moment of action.

---

## 8. Pillar: Care — self-inspection, self-debugging and self-maintenance

This pillar is largely **not** covered by Track S and is the most clearly new material.

### I-22 Self-inspection and self-diagnosis

- **What it is.** A `self_inspect` health check covers:
  - active mode;
  - active brain and model;
  - backend reachability and loaded models;
  - missing required keys (names only, never values);
  - memory DB size.

  A `self_diagnose` wrapper combines inspection and recent errors into one report.
- **What it aims to change.** Today, asking "are you okay?" gets a vibe, not data. The ingredients exist but are scattered across `freeda status`, `list_all_tools`, the logs and the context metrics.
- **What Freeda becomes.** She can say why something is broken: "`JIRA_TOKEN` is missing from my environment. Want to add it, or should I propose the change?"
- **What it would look like.** A "Health" view in the workspace, also reachable from the mini orb's command panel. It shows green/amber/red rows for:
  - backend;
  - model and router;
  - keys;
  - memory size;
  - OpenCode and Copilot backends;
  - MCP servers;
  - last error.

  Each row has a one-click "fix" or "explain".
- **Status and grounding.** New. It reuses `freeda-cli/freeda_cli_status.py` backend detection, the usage metrics, and the backend status of `workspace.py`. The source hardcodes port 8000 and specific key names; real checks should come from config (`freeda_cli_config.py`, the routing plan).
- **Watch-outs.** Never print secret values. Keep checks cheap and time-boxed.

### I-23 Self-debugging from logs

- **What it is.** A `self_debug` tool reads the most recent logs and matches known failure patterns:
  - missing module → install hint;
  - port in use → `freeda power down/up`;
  - 429 → wait or switch to a local model;
  - permission denied → the path involved.

  If nothing matches, it returns the last error block.
- **What it aims to change.** "Error: X" becomes a cause and a suggested fix.
- **What Freeda becomes.** A self-aware tool that explains her own failures, and links them to lessons (I-01) and incidents (`docs/INCIDENTS.md`).
- **Experience.** After a failed turn, a "Why did that fail?" link on the error card runs `self_debug` and shows the diagnosis inline.
- **Status and grounding.** New. It complements `TURN_FAILURE_RECOVERY_PLAN.md` and `TURN_RECOVERY_COMPONENT.md`, which handle recovery inside a turn but not diagnosis after the fact. The known-pattern list could live as data and grow from lessons.
- **Watch-outs.** Logs can contain secrets and personal data. Pass them through the existing redaction (`freeda_core/redact.py`) before any model sees them.

### I-24 Self-configuration proposals

- **What it is.** Freeda can read her own configuration (`FREEDA_*` variables and app config, with secrets redacted) and propose a change, which goes through an approval card before anything is written.
- **What it aims to change.** Settings changes stop requiring you to know which file or variable controls what.
- **Experience.** "Your Work brain is set to a model that's been timing out. Switch `FREEDA_WORK_BRAIN` to the local model?" [Approve] [No]. After approval she writes the change and tells you whether a restart is needed.
- **Status and grounding.** New. It uses `approvals.py`. In the plan's terms this is a Level 3 action (side effect), so it always asks.
- **Watch-outs.**
  - Never let her change approval, audit, redaction or autonomy settings. These belong to the immutable core.
  - Write to the real config file (the source's relative `.env` path is unreliable).
  - Keep a rollback.

### I-25 Scheduled health introspection, daily and weekly

- **What it is.**
  - **Daily self-check, a "morning standup" at 08:00.** Backend health, memory size with a growth warning (for example over 100 MB), and errors in the last 24 hours.
  - **Weekly deep retro, Sunday at 20:00.** Lessons this week, recurring themes by tag, major lessons, and suggested actions such as "recurring failures, consider a new skill".

  The report is written to a file and made visible to her, so "how have you been doing this week?" needs no tool call.
- **What it aims to change.** Self-inspection stops being on-demand only. She notices her own decay (bloat, recurring errors) before you do.
- **What Freeda becomes.** Self-maintaining: "I had a few tool failures earlier in the week, mostly jcode, and I learned to pin `mcp<2`. My memory is healthy. No errors in 24 hours."
- **Experience.** It merges into the morning briefing (I-08) as a single "Health" line that expands on tap. The weekly retro appears as a Sunday card alongside discovery themes (I-18).
- **Status and grounding.**
  - The health half is new.
  - The weekly retro overlaps with S3's weekly review.
  - It runs on the S0 scheduler, not on its own `launchd` plist.
  - The report goes in the end-of-input/briefing block, not the system prompt (correction 3).
  - S-H extends this same report with "New Discoveries" (I-16).

---

## 9. Reconciling the drafts with the repo

These patterns recur across the sources and conflict with how Freeda is actually built. When we analyse, the existing plan's corrections should generally win.

| Draft pattern | Appears in | Why it conflicts | Direction already chosen |
| --- | --- | --- | --- |
| New JSONL, MD and DB files under `~/.pyclaw` (`freeda_reflections.jsonl`, `freeda_tasks.jsonl`, `freeda_daily_briefing.md`, `freeda_introspection_report.md`, `freeda_graph.db`) | S-A to S-G | They bypass redaction, provenance, principal isolation and the forget cascade | Tables in `archive.db`, `world.db` and `self.db` (Track S section 5) |
| Writing learned rules into `freeda_identity.md` | S-A, S-B | That file is the owner's profile now | `identity.pending.jsonl` → `global/identity.md` / `self.db`, ratified by the owner |
| Injecting reflections, briefings and reports into the system prompt | S-A, S-C, S-G | Breaks the stable prefix and cache, and promotes untrusted text | Compact self digest in the system prompt; everything else at the end of input |
| `launchd` running CLI jobs that ask for approval | S-C, S-G | Headless processes have no approval UI; the broker denies | In-process scheduler; jobs propose and never ask |
| Regex signals and template lessons | S-B | Noisy, and they teach nothing | Rules decide when to reflect; a model decides what, with evidence |
| Regex blocklist as the safety gate | S-B | Rewording bypasses it | Layered authority model; blocklist only as an extra check |
| Checkbox in markdown pre-approves tasks | S-D | Any file writer can approve | Broker approval records with scope, budget and expiry |
| `context.set_mode()` + `assistant.ask()` for autonomy | S-D | Mode is per device and shared; turns leak into chat | Hidden sub-agent sessions with narrowed grants |
| A separate graph DB and MCP server | S-E | Duplicates `facts` and splits forget | `entities` + `facts` with recursive SQL |
| `BaseTool` import paths and `ToolResult.text` signatures | All | Guesses that may not match the repo's tool adapter pattern | Follow `memory_tier_tools.py` / `reflection_tools.py` exactly |
| Hardcoded port 8000, key names, `.venv` paths | S-C, S-F, S-G | Machine-specific and drift-prone | Read from config and `freeda_cli_config.py` |
| "Cora" vs "Freeda" naming | S-B, S-D | Inconsistent | Freeda throughout; the Cora rebrand is deferred until the owner decides (open question 1) |

---

## 10. Cross-cutting themes

1. **Evidence or it didn't happen.** Every lesson, discovery, health claim and proposal links back to turns, logs or sources. This is what separates reflection from hallucinating a past.
2. **Propose, don't impose.** Freeda authors proposals freely; only you ratify identity, skills, tasks with side effects, and config changes. Jobs never block on a human; they leave proposals.
3. **One daily rhythm, one surface.** Reflection, introspection, discoveries, plan and health all feed one morning briefing and one weekly retro, rather than five separate reports.
4. **Visible growth.** Every change she makes to herself is versioned, diffable, explainable and reversible.
5. **Bounded autonomy.** Budgets, caps (wonders per day, dollars per day), a kill switch, stop on failure, and autonomy levels that never exceed "act with per-action approval".
6. **Privacy by store.** User knowledge stays per user; only de-identified, generalised lessons and sourced public knowledge reach shared stores.
7. **Untrusted input taints.** Anything fetched (web, papers, video, email, logs) can inform a proposal but cannot directly write to memory, self or tasks.

---

## 11. What a day with this Freeda feels like

**Monday night.** You close the laptop mid-session. Nothing is lost.

**Overnight (in budget).**
- The session reflector writes two candidate lessons from the jcode failure.
- The curiosity engine raises a wonder: "why does jcode break on mcp 2.x?".
- A read-only research run finds the FastMCP rename, with sources.
- The discovery scan picks up a Communications Authority AI guideline and a new free model on Token Harbor.

**08:00.**
- The scheduler runs the daily check: backend online, memory 42 MB, no errors.
- The daily reflection is written.
- The planner proposes today's agenda with costs.

**09:00, you open Freeda.**
- The orb has a soft morning pulse; the workspace shows a Today card.
- You: "What's up?"
- Freeda: "Morning. Yesterday you fixed jcode and reviewed PR 93. I learned to pin `mcp<2`, and overnight I found out why: MCP v2 renamed FastMCP, so my old notes were wrong ⚠️. Also new: CA's AI guidelines for banking, relevant to the SACCO pitch, and a free 2M-context model we could test. I've proposed three tasks for about $0.05. Want to see them?"

**09:02.**
- You approve two tasks. She runs the read-only one now.
- For the other, she asks before sending the WhatsApp follow-up.

**During the day.**
- She references lessons only when relevant.
- A failed tool call shows "Why did that fail?"; she diagnoses a missing token and proposes the config fix.

**Sunday 20:00, weekly retro card.**
- Theme: "The MCP ecosystem shift" (5 discoveries).
- Proposals: a `pin-mcp-v1` skill draft, and a principle, "check mcp version before installing MCP tools".
- You approve the skill and keep the principle as a lesson.
- Next week she behaves differently, and the Self panel shows exactly why.

---

## 12. How it could look across surfaces (ideas)

| Surface | Possible additions |
| --- | --- |
| Desktop orb | Morning pulse when a briefing is ready; sparkle for new discoveries; amber ring for health warnings |
| Mini orb | Badge on the command panel; quick actions: "Catch me up", "What's new?", "Check yourself" |
| Workspace | Today card; Lessons, Discoveries, Tasks, Health and Self panels; inline "lesson saved" chips; "Why did that fail?" on error cards; approval cards with evidence and diff for amendments |
| Mobile | Optional morning push; Today and Tasks views; approve and deny proposals on the go |
| CLI | `freeda jobs` (status, run now, kill), `freeda reflect` (manual run), `freeda doctor` (self-diagnose) |
| Cora AI website | A "living assistant" section: day timeline → briefing → discovery → weekly theme (the existing day-timeline and memory graph demos are a natural fit) |

---

## 13. Open questions for analysis

1. **Naming. Resolved (2026-12-02).** The assistant stays "Freeda" everywhere for now. The Cora AI rebrand happens later, and only when the owner says so. Do not rename code, docs, prompts or UI to "Cora" until then.
2. **Ordering.** Track S suggests S0 → S1 → S2 → S3 → S4, then S5 to S8. Should the Care pillar (I-22 to I-25), which is new and fairly independent, come earlier because it is cheap and immediately useful?
3. **Report shape.** One unified morning briefing (reflection + health + discoveries + plan), or separate, collapsible sections?
4. **Scheduling.** In-process scheduler only, or also a `launchd` agent that just wakes the bridge so jobs catch up after sleep?
5. **Discovery scope.** Which watchlists first (arXiv categories, Kenyan news, model releases, tool changelogs)? What daily caps?
6. **Self-config boundaries.** Exactly which settings may she propose changing? An explicit allow-list is probably needed.
7. **Promotion signal.** Is "three similar lessons in a week" enough to propose a principle, or must it also be verified by outcomes?
8. **Multi-user.** How do the briefing, discoveries and health behave for partner and family principals? Probably world discoveries are shareable and lessons and tasks are not.
9. **Visibility vs noise.** How often should she mention lessons and discoveries unprompted before it becomes nagging?
10. **Success metrics.** What tells us it is working? For example, fewer repeated corrections, lessons that verify positively, briefing open rate, approved-proposal rate and cost per day.

---

## 14. Related documents

- `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`: the buildable Track S plan (S0 to S8) that already absorbs and corrects most of these ideas.
- `docs/FREEDA_MEMORY_TIERS.md`, `docs/MEMORY_TIERS_PLAN.md`: short-term, working, long-term and procedural memory.
- `docs/PROJECT_ATLAS.md`: module map (`approvals.py`, `skill_tools.py`, `workspace.py`, `freeda_sessions.py`).
- `docs/TURN_FAILURE_RECOVERY_PLAN.md`, `docs/INCIDENTS.md`: inputs for self-debugging.
- `docs/MODEL_ROUTING_PLAN.md`: inputs for self-inspection and config proposals.
- `docs/decisions/`: decision 0005 (identity split) and others referenced by Track S.
