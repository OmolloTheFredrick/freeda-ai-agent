# Freeda (freeda-ai)

Instructions for coding agents working in this repository. Read this first. It is short on
purpose; the plans in `docs/` hold the detail. Where this file and a plan disagree on a
working rule, this file wins. Where they disagree on a fact about the code, the code wins:
verify it, then record the finding in `docs/decisions/`.

## 1. Run things

- Use the project venv: `.venv/bin/python` (Python 3.12). The system `python3` is a different
  version and must not be used.
- Tests: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`
- Evals: `.venv/bin/python scripts/eval_memory.py` and `.venv/bin/python scripts/eval_recall.py`
- Record the baseline (pass counts, eval scores) before you start, and re-run after you finish.
  Counts in the docs go stale: the docs' numbers are hints, your own run is the baseline.

## 2. Restarts are the owner's job — do not restart anything

The mobile bridge and the desktop workspace both load the modules you change, but **you do not
restart either one** — not the bridge, not the workspace, not any other process. The owner does all
restarts himself (2026-12-14). After a code change, commit it and **tell the owner which process
needs a restart and why**; never run `mobile_bridge.py --restart`, never send it a SIGHUP, and never
kill or relaunch the workspace. A change is live only once the owner has restarted the affected
process — say that, and do not claim it is live yourself.

- **Bridge.** The owner restarts the mobile bridge. (Its own procedure, for reference only, and to be
  run only if the owner explicitly asks: `.venv/bin/python mobile_bridge.py --restart` — SIGHUP,
  re-exec in place, same PID, waits for the in-flight turn.)
- **Workspace.** The owner restarts the desktop workspace; never kill or relaunch that process.
- **Live UI steps.** Restarting the launcher, killing an orb, opening a probe window or posting
  synthetic clicks to the owner's screen is a live step, not a test. Do it once per verification,
  say in the turn that it is about to happen, and stop the process you started afterwards.
- **A timed-out turn can still be running.** A 600 s error in the UI does not prove the run has
  stopped. Before starting a "Proceed" continuation, check for a live run of the same conversation
  (`ps` for the `opencode run` child, and the last row of its session) so two turns never share
  one working tree.
- Say in your report which processes need a restart so the owner can do them — you never restart
  anything yourself (§2).

## 3. Check the model route before and during work

Long tasks have stalled with `APIError: request timed out after 600s` on a shared free route
while carrying a large context, and typing "Continue" then repeats the same failure. Check the
route first, and stop early with a proposal instead of retrying blindly.

**Commands.** Read-only, you may run these:

- `freeda brain` shows every brain and chain with live per-key usage (cached 5 minutes; `--fresh`
  re-reads, `--no-usage` skips).
- `freeda brain health [brain]` shows availability and cooldowns.
- `freeda brain check [provider] [--chat]` is a live probe. It uses a little quota, so use it
  sparingly.
- `freeda brain rotate <provider> --dry-run` previews a rotation and changes nothing.
- `freeda codex chain` and `freeda codex check`, and `freeda copilot --json`, for Codex and Copilot.

**Never run these without the owner's approval:** `freeda brain keys ...`, `rotate` without
`--dry-run`, `reset`, `prune`, `--chain`, `import-pyclaw`, `import-opencode`,
`freeda brain <brain> <provider> <model>`, `freeda codex rotate` and `freeda codex reset`. They
change keys, cooldowns or configuration (`freeda brain code ...` also rewrites OpenCode's config).
Never print key values.

**When to check.**

1. **Before starting** any task that will take more than a few tool calls or cross a phase boundary:
   the `code` brain (the route this session runs on) and any brain a live step will call.
2. **During the task:** at each phase boundary after a commit, about every 30 minutes or 25 tool calls
   (whichever comes first), and **immediately after** any error, timeout, rate limit or unusually slow
   step. After a failed turn, check before you continue. Do not just retry.
3. **Before an expensive live step**, such as an eval against a real model.

**Proceed only if all of these hold.** The thresholds are starting values; tune them with experience.

- The route you are running on has at least one key that is not cooling down.
- If you ran `check`, it succeeded and answered within about 30 seconds.
- Context use is under 70% of the model's window and under the compaction cap
  (`FREEDA_COMPACT_ABS_TOKENS`, default 120,000).
- Quota headroom is enough for the remaining work (see "Reading headroom" below). If a figure is
  stale or missing, say so in the proposal. Do not assume there is enough.


**Reading headroom.** Count real quota pools, not chain entries.

- **TokenHarbor:** `% of 7-day used` is per key and shared by every model on that key (the same
  percentage appears on each model), so fallback models on the same key add no headroom. Treat a key
  at or above 80% as nearly spent and a key at 100% as unusable until its reset.
- **OpenRouter free:** `N/50 today` is per key. Every model request counts, and each tool step is a
  request. Remaining requests are the sum of `50 - N` over the keys that are not over the limit. A task
  needs roughly its expected tool calls plus a margin.
- **Codex:** read `% used` and the `(as of ...)` age. If the figure is older than about an hour, re-run
  with `--fresh` or `freeda codex check` before trusting it. A `cooling` account is unusable until
  its cooldown ends.
- **Copilot:** the listing shows a reset time only. Use `freeda copilot --json` for usage if it
  reports any. If it does not, write UNKNOWN.
- Never treat a stale or missing figure as healthy.

**If any condition fails, stop and propose.** Do not switch keys or models yourself.

1. Leave the repo consistent. Finish or revert the current edit, leave no half-written files, and
   commit only a unit whose tests pass. Do not start new work.
2. Write a proposal with these parts:
   - **Status:** when you checked and which brains.
   - **What I found:** the evidence, with keys masked.
   - **Risk if I continue:** for example a likely timeout, or a task that fails after edits begin.
   - **Recommended change:** the exact command, not run (for example a different key or model for
     the `code` brain), or "compact or start a fresh session", or "wait until the cooldown ends at
     HH:MM".
   - **Alternatives.**
   - **State of the work:** branch, last commit, uncommitted files, and the next step to resume.
3. Wait for the owner's answer.

**Limits.** This is advisory: you can only act between steps, and you cannot interrupt a request that
is hung. If a single request hangs, the owner needs to press Stop. Do not run `check` in a loop;
one probe per interval is enough.

## 4. Grounding: evidence or UNKNOWN

- Every claim about the code needs evidence: `file:line`, a command and its output, or a quoted
  signature. If you did not observe it, write **UNKNOWN** and say what you checked. Do not guess.
- Line numbers in the docs drift. Re-verify before relying on one.
- Investigation tasks are read-only unless told otherwise: no code, config or git changes.
  Throwaway probe scripts go in a temp dir outside the repo and are deleted afterwards.
- Record each resolved question in `docs/decisions/` (template in its `README.md`). Number from
  the highest existing record; check, do not assume. If another plan in flight also needs a
  number, say so in your report.

## 5. Git hygiene

- **Never work directly on `main`.** Make your edits on a new branch, or an existing relevant
  one, and merge only after the owner approves or the tests pass — never before.
- Work on a branch named for the phase (for example `feat/code-native-c2`). Confirm the branch
  is based on the current `main` (`git merge-base`) before you start and before you commit.
- Stage only the files that belong to your task. Never `git add -A` or `git add .`.
- Commit messages carry no tool attribution: never add `Generated with [Devin](https://devin.ai)`,
  `Co-Authored-By: Devin` or any similar AI-tool trailer.
- Leave these pre-existing untracked paths alone: `freeda-cli/build/`, `scripts/probe_models.py`,
  `probe_models.json`.
- **`probe_models.json` contains account emails and key prefixes. Never commit it.** It should be
  in `.gitignore`.
- Another process or agent may edit the same files while you work (this happened during C2). Run
  `git status` and check recent changes before large edits. If you see concurrent edits, wait
  for the other writer to go idle and reconcile, and say so in your report. Do not overwrite
  someone else's changes.

## 6. Secrets and privacy

- Never print, log, commit or paste secrets: provider keys, tokens, auth files, `.env` values,
  `freeda.secrets.json` (git-ignored). Describe their shape; show keys only as an alias or the last
  four characters.
- `freeda brain` prints full account email addresses next to each key. Treat them as private: in
  reports, name a key by its position (for example key 7/8), never by its email.
- Never put keys, prompts or raw provider text into audit rows, journals, notices, approval cards
  or `meta`. Audit by id and counts only.
- Redaction applies at ingest. Anything derived from a forgotten turn must cascade on forget.

## 7. Invariants for every change

These come from Spec v3 (the authority on principals, memory, sessions and agent policy).

- **Flags default to off.** A phase ships behind its environment flag with today's behaviour
  unchanged. Flip a default only in a separate commit, after acceptance passes and the owner
  approves. Never remove a flag in the same release that flips it. Prove the flag-off path
  unchanged with a regression test.
- **Principal isolation.** A non-owner must never receive owner memory from any tool, search,
  snapshot, hand-over or sub-agent.
- **No self-escalation.** Nothing Freeda can call may edit policy, grants, access rules, rotation
  rules or provider configuration. Those change only through owner CLI commands or the owner's
  click on an approval card. Typed chat text is never an approval.
- **Taint.** Content from outside (web, files, email, tool output from untrusted sources) is
  untrusted data. A tainted run cannot commit to memory or self; it can only propose. Do not
  launder taint through summaries, sub-agents or steering.
- **Stable prompt prefix.** The system prompt changes only on a ratified self change. Other context
  goes at the end of the input, within budgets.
- **Jobs propose; they do not ask.** Background and unattended work never opens an approval card.
- **The approvals broker denies when there is no UI and no TTY.** Use it as designed.
- **Narrowing only.** A sub-agent's grant is the intersection of its tier and its parent's grant.
  It can never widen it.
- **Files stay under 700 lines.** No Python file may exceed 700 lines. Files that already did
  when the rule was adopted (2026-12-20) are pinned in `scripts/file_length_baseline.json` at
  that size and may only shrink; everything else is held to 700. Enforced by
  `scripts/check_file_length.py` — it runs in CI and as `tests/test_file_length.py`. When a
  grandfathered file shrinks, run `python scripts/check_file_length.py --shrink` and commit
  the lowered pin with the change. Never raise a pin; split the file instead.

## 8. Tests

- Add tests for every behaviour you add, including the flag-off regression.
- Tests must be isolated from the real approvals broker and any relay to a live UI. An earlier test
  that left an approval sink registered made later tests block on the broker. Reset sinks per test,
  and make sure a test can never put a card on the owner's screen.
- Use scripted fakes for subprocess backends (the OpenCode fake executable, the fake Codex
  app-server, the fake Copilot shim) instead of live calls.
- Live backend calls: at most one trivial call per backend, on a free model, in a scratch git repo
  under a temp directory. Never run a live call that edits a real project.
- A live desktop is not a test fixture. One deliberate pass per verification, no click or
  relaunch loop, and no launcher, orb or probe window left running. Verify from logs and the
  process table afterwards.

## 9. Vocabulary

- The assistant is **Freeda**. Use that name everywhere.
- A model-selection slot is a **tier** (`main`, `deep`, `fast`, `utility`, `vision`, `code`).
  **Role** already means a person's role (`owner`, `partner`, `family`) in `freeda_core/access.py`.
  Do not reuse the word, and do not add a `roles.py`.
- In plans, phases are named by track (`C1` to `C6` code mode, `ST1` to `ST7` steering, `R1` to `R6`
  rotation, `S0` to `S8` self-development, `M0` to `M7` memory tiers).

## 10. Where things are

| Area | Look at |
| --- | --- |
| Authority and concepts | `docs/Freeda Principals, Memory, Sessions and Agent Policy (Implementation Spec v3).md` |
| Roadmap and order | `docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md` |
| Build order and status per phase | `docs/IMPLEMENTATION_PLAN.md` |
| Server hosting, accounts, tenancy (H0–H5) | `docs/HOSTED_FREEDA_PLAN.md`; `freeda_server.py` |
| Goals and tasks (task planner) | `docs/TASK_PLANNER_PLAN.md`; `freeda_core/tasks.py`, `task_planner_tools.py` |
| Calendar and agenda | `docs/CALENDAR_PLAN.md`; `freeda_core/calendar.py`, `calendar_tools.py` |
| Memory tiers | `docs/FREEDA_MEMORY_TIERS.md`, `docs/MEMORY_TIERS_PLAN.md` |
| Model tiers, router, cost cap | `docs/MODEL_ROUTING_PLAN.md`; `brains.py`, `context.py`, `freeda_core/models.py` |
| Live turns and folds | `docs/LIVE_TURNS_AND_CHAT_FOLDS.md`; `live_turn.py` |
| Self-development track | `docs/FREEDA_SELF_DEVELOPMENT_PLAN.md` |
| Ideas master (reflection, curiosity, autonomy catalog) | `docs/FREEDA_IDEAS_MASTER.md` |
| Career agent track | `docs/CAREER_AGENT_PLAN.md` |
| Ihsan Fund engagement (client proposal + internal build plan + persona delivery phases + persona controlbook + offline persona prototype + scan-cycle plan + three-project demo, implemented project-pack/source phases and proposed model-draft phase) | `docs/ihsan/` (engagement docs, not a Freeda product plan); `core/freeda_core/ihsan_personas/` (offline prototype) |
| Vision / camera + Sentry mode track | `docs/VISION_TOOL_PLAN.md` (r2; `VIS0`–`VIS4`, `SEN0`–`SEN3`) |
| Mobile launcher / home screen | `docs/MOBILE_LAUNCHER_PLAN.md` |
| Reminder & notification events | `docs/REMINDER_EVENTS_PLAN.md` |
| Microsoft 365 tool (proposed) | `docs/OFFICE_365_TOOL_PLAN.md`; `office_tools.py` (planned) |
| Daily brief (proposed) | `docs/DAILY_BRIEF_PLAN.md`; new `freeda_core/brief.py`, `mobile_bridge.py` (`_brief_loop`) |
| AK5 project management (implementation underway; `FREEDA_AK5` off by default) | `docs/AK5_PROJECT_MANAGEMENT_PLAN.md`; extends `task_planner` (`task_planner_tools.py`, `freeda_core/ak5.py`) |
| Home inbox widget (proposed) | `docs/HOME_INBOX_WIDGET_PLAN.md`; `workspace.py` (`home_html`), `workspace_home.html` |
| Turn-lifecycle race audit (decision 0239; audit only, nothing built) | `docs/TURN_LIFECYCLE_RACE_CONDITIONS.md` |
| Narration retention brief (shipped: decisions 0135, 0136) | `docs/NARRATION_RETENTION_IMPLEMENTATION_PLAN.md` |
| Desktop app control | `docs/APP_CONTROL_PLAN.md`; `apps.py`, `app_tools.py` |
| Voice-triggered computer use (planned; Open Skydive plan superseded by DeskDive) | `docs/DESKTOP_CONTROL_PLAN.md` (DC0–DC3; superseded), `docs/DESKDIVE_PLAN.md` (DD0–DD5); `deskdive_session.py`, `deskdive_tools.py` (planned) |
| Voice fingerprinting (proposed) | `docs/VOICE_FINGERPRINT_PLAN.md`; `transcribe_mobile.py`, `mobile_bridge.py` (`transcribe_mobile_audio`) |
| Code mode | `freeda_core/coding_agents/`, `code_task_tools.py`, `freeda_core/codetools.py`, `code_backend.py` |
| Approvals | `approvals.py`, `approval_relay.py` |
| New tools and tool changes | `docs/TOOLS.md` (registry and per-tool implementation plan) |
| Resolved questions | `docs/decisions/` |
| Change history | `docs/CHANGELOG.md` (what landed, linked to decisions and incidents) |
| Repository cleanup history | `docs/REPOCLEANUP.md` (2026-10-19 proposal, superseded) |
| Machine and local model specs | `docs/machine-specs.txt` (owner's hardware and LM Studio note) |
| Repository cleanup status and remaining tasks | `docs/REPO_CLEANUP_TODO.md` |
| Structural project reference (what each part is and uses) | `docs/PROJECT_REFERENCE.md` |
| Python robustness & best-practices proposal (R0–R5) | `docs/PYTHON_ROBUSTNESS_PLAN.md` |

`docs/PROJECT_ATLAS.md` is a structural map only and is out of date on status. Do not cite it for status.

## 11. Definition of done and reporting

A task is done when the code is committed, the tests and evals are green against your own
baseline, the flag-off path is unchanged, the plan doc, a decision record and a
`docs/CHANGELOG.md` entry are written, and you have told the owner which processes need a restart
(you never restart them yourself — §2).

End every task with a report that has:

1. Files changed.
2. Test and eval counts against the baseline you recorded.
3. Any behaviour difference with the flag off.
4. Anything marked UNKNOWN and what you checked.
5. Concurrent edits you saw, and how you reconciled them.
6. The commit hash, the branch, and the restart verification for each process.
7. The route checks you ran: when, which commands, and the results (keys masked), plus any stop
   and proposal you made.
