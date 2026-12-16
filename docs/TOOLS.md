# TOOLS — registry of new tools and changes to existing tools

- Status: living document; append a new dated entry per tool, never rewrite an old one.
- Last verified: 2026-11-30, against the working tree at commit `b601131`
  (`feat/workspace-improved-visuals`).
- Basis: the code on disk, checked with the commands in §4. Where a claim was not
  observed, the entry says **UNKNOWN** and what was checked.
- Companion documents: root `AGENTS.md` (working rules and invariants),
  `docs/AGENTS.md` (document rules), `docs/decisions/` (one resolved question per
  record), `docs/CHANGELOG.md` (what actually shipped).

This is where a tool we plan to add, or a change to an existing tool, is recorded
before it ships: what it does, how it is wired, its gate, its tests, and what is
still unknown. A plan here is **intent**, not status; status lives in
`docs/IMPLEMENTATION_PLAN.md` and in the entry's own `status:` line.

**Status words:** `planned` · `in progress` · `shipped` · `reverted` ·
`superseded` (link the record that replaced it).

## 1. How a tool is wired (verified 2026-11-30)

1. **Base class and result type.** A tool subclasses `BaseTool`
   (`pyclaw.agents.tools.base.BaseTool`; re-exported at `file_tools.py:8`) and
   returns `ToolResult` (`pyclaw.agents.types.ToolResult`). See the existing
   adapters in `status_tools.py:13-14` and `freeda_core/codetools.py:30-31`.
2. **Registration.** Tools are instantiated and added to one ordered list in
   `agent.py` — imports near `agent.py:59`, registration near `agent.py:246`
   (`ordered.extend([StatusSetTool(), StatusGetTool()])`). If it is not in that
   list, the agent never sees it.
3. **Mode gating.** `context.py` loads `freeda_tools.json`
   (`TOOLS_CONFIG_NAME`, `context.py:250`; `reload_tool_config`,
   `context.py:458`). The `modes` map decides which tools a mode gets. Verified
   values: `work` and `terminal` are `"*"` (all tools), `chat` and `plan` are
   explicit lists, and `code` is `[]` — so **no PyClaw tool is attached in code
   mode**; code turns use the code backend's own tools.
4. **Approvals.** A tool that causes an outside side effect asks first:
   `approvals.ApprovalRequest` (`approvals.py:55`) through
   `approvals.BROKER.request(request, timeout=300.0)` (`approvals.py:156`). A
   worked example is `freeda_core/codetools.py:437`. With no sink the broker
   denies (fail closed).
5. **Tests.** pytest under `tests/`; subprocess backends get a scripted fake
   instead of a live call (root `AGENTS.md` §8). Add the flag-off regression when
   a flag is introduced.

**Definition of done for a tool:** code + tests green against a baseline you ran
yourself; the flag-off path unchanged; a decision record if a choice was made; a
`docs/CHANGELOG.md` entry; the processes that load it restarted and verified.

## 2. Entry template

```markdown
### YYYY-MM-DD — <tool name> [status: planned | in progress | shipped]

- Question / goal: one or two lines.
- Evidence (verified YYYY-MM-DD, commit <hash>): `file:line` or a command and its
  output for every claim about the code. Name the symbol, not only the line.
- Design: the tool surface (name, actions, arguments), what it wraps, and the
  gate it sits behind.
- Plan: numbered, verifiable steps (files, registration, config, tests, docs).
- Acceptance: how a reviewer proves it works, including the denial path.
- Open questions / UNKNOWN: what was not checked, and what is needed to settle it.
```

## 3. Entries

### 2026-12-16 — `brief` [status: shipped]

- **Goal.** Read back the owner's deterministic daily brief.
- **Evidence (checked on `feat/daily-brief`, from `docs/daily-brief-plan`).**
  `freeda_core/brief.py` composes and writes the brief; `mobile_bridge._brief_loop`
  schedules it; `workspace._brief_card_html` renders the Home card;
  `approvals.ApprovalBroker.pending_count` is the live-card count.
- **Design.** A read-only `BaseTool` (`brief_tools.BriefGetTool`, `name="brief"`),
  owner-only, one `day` argument ('today' / 'yesterday' / YYYY-MM-DD); it never writes a
  brief (the 08:00 loop does). Registered in `agent.py`; offered in chat/plan/voice
  (`freeda.modes.json`, `context.py`). No side effect.
- **Verification (2026-12-16).** `tests/test_brief.py` (**23 passed**); full suite
  **1,636 passed, 6 failed** (the same six pre-existing on `main`).
- **Decisions.** 0202.
- **Open questions / UNKNOWN.** Phone delivery depends on the open R2.1 notice handler.

### 2026-12-06 — career tools (`career_profile`, `career_briefing`, `career_jobs`, `career_tailor`, `career_apply`) [status: shipped — all five tools built]

- **Goal.** A daily, honest career briefing (new roles scored against the owner's
  CV), tailoring from facts the owner wrote, and a visible-browser apply that
  fills what it can and submits only after an approval card.
- **Evidence (verified 2026-12-06 at `ad1b701`).** Owner-only tools use
  `access.current()` → `OWNER_LOCAL` → role compare (no `require_owner` helper);
  taint is a process-global dict (`memory_file_tools.py:384-394`); `ephemeral=True`
  skips extraction (`local_qwen_client.py:2036,2216`); Exa runs through
  `exa_tool._call_mcporter`/`ExaSearchTool.execute` and returns trimmed text;
  `brains.health` is the route check; notices reach phones through
  `recent_notices.emit(push=push_event)`; `ReadPdfTool`/`ReadDocxTool` are tool
  classes. Full answers: decision 0162.
- **Design.** Five `BaseTool` adapters in `career_tools.py` over
  `freeda_core/career/` (profile, store, search, score, briefing, daily, tailor)
  plus `career_browser.py`; flags `FREEDA_CAREER` (master, default 0) and
  `FREEDA_CAREER_APPLY` (default 0, apply only). Chat gets the read tools
  (`career_briefing`, `career_jobs`); `work` gets all; `research`/`review` and
  `code` get none. `set_cv`/`set_prefs`/`import_cv`/`forget` raise an approval
  card (kind `career_profile`); `career_apply` raises two (fill, then submit).
- **Plan.** CA1 storage/profile; CA2 search/score; CA3 daily + briefing tool and
  `_career_loop`; CA4 tailoring + fact check; CA5 browser/apply (Playwright only
  here); CA6 workspace/phone UI. Each phase: tests, `IMPLEMENTATION_PLAN.md`,
  `CHANGELOG.md`, this entry's status, decision records.
- **Acceptance.** With `FREEDA_CAREER=0` no tool is registered and no file is
  touched; a non-owner is refused; set/forget deny without an approval sink;
  posting text cannot change the tools a scoring call uses (`use_tools=False`);
  the daily job never opens an approval card; `career_apply` refuses an
  off-allowlist domain, LinkedIn/Indeed Easy Apply, or an unattended context;
  D5's fill → review → approve → submit path is the only submit path.
- **Progress.** `career_profile` shipped (CA1, decision 0163): CV + preferences under
  `career/`, one approval card per write, owner only, `FREEDA_CAREER` default off;
  tests `tests/test_career_profile.py` (13) and `tests/test_career_store.py` (9).
  `career_jobs` shipped (CA2, decision 0165): list/show/shortlist/dismiss/search_now
  over `freeda_core/career/search.py` and `score.py`; `tests/test_career_search.py` (5),
  `tests/test_career_score.py` (7), `tests/test_career_jobs.py` (8). SCORING calls the
  model with `use_tools=False`, `ephemeral=True` on `utility`, and a per-turn taint
  reset was added to `local_qwen_client` (decision 0162 corrections).
  `career_briefing` shipped (CA3, decision 0167): `daily.run` (idempotent per local day,
  `brains.health` route gate, one notice) plus `briefing.py`; `mobile_bridge._career_loop`
  drives it; `tests/test_career_daily.py` (8).
  `career_tailor` shipped (CA4, decision 0168): `tailor.py` (`draft_documents` with
  `use_tools=False`, `ephemeral=True`, tier `main`; `check()` flags invented employers,
  years, degrees, percentages, metrics and names; files under `applications/<job_id>/`) and
  the `career_tailor` tool (`draft`/`show`); `tests/test_career_tailor.py` (10).
  `career_apply` shipped (CA5, decision 0169): `career_browser.py` — a narrow Playwright
  wrapper (no `evaluate`) with an ATS allowlist and LinkedIn/Indeed exclusion, and the
  two-card `start`/`cancel`/`status` flow (fill from approved values only, screenshot,
  submit only after card #2); `profile.json` gained a `contact` object; `playwright` and
  `greenlet` are pinned (decision D8); `tests/test_career_apply.py` (19). All five career
  tools are now built. CA6 wires the desktop Home briefing and pipeline widgets
  (`workspace._career_html`, decision 0172); the mobile endpoint and card remain open.
  CA7 adds `add_link` (paste a URL), `from_email` (Gmail job alerts) and `rescore` to
  `career_jobs`, and persists each posting's description (decisions 0173, 0174).
- **Open questions / UNKNOWN.** The workspace notice bridge method and the final
  UI wiring (CA6); the exact Exa posting field format (CA2 parses defensively); the
  fact check can flag a legitimate synonym the CV does not carry; D6's optional
  pandoc PDF export is not built (Markdown only).
### 2026-12-02 — `system_diagnostics` [status: shipped]

- **Goal.** Let the model read the Mac's live vitals — CPU, memory, disk, network,
  GPU, thermal, battery, fan, top processes — so it can answer "how is the machine
  doing?", explain slowness, or check headroom before a heavy job, without a screen.
- **Evidence (verified 2026-12-02, branch `feat/system-diagnostics`).**
  - Three copies of the same readers existed. The live one is inside `freeda.py`
    (`SYS_PAGE` at `freeda.py:410`; collectors `freeda.py:1320-1439` under the old
    line numbers; `sys_poll_loop` at `freeda.py:1958`). The other two are the
    orphaned `system_widget.py:40-167` and `metrics_widget.py:35-171` — `git grep`
    finds no code reference to either, only doc mentions (`README.md:275`,
    `docs/PROJECT_ATLAS.md:167,247`, `docs/REPOCLEANUP.md:35`). A tool built on a
    fourth copy would drift from the panel.
  - The collectors use `psutil` plus a few sudo-free shell commands (`sysctl`,
    `vm_stat`, `ioreg`, `pmset`, optional `iSMC`), each best-effort: a missing tool
    yields `None` or `"Unknown"`, never an exception.
  - `system_diagnostics` matches no `freeda_core.policy.SIDE_EFFECT_PATTERNS`
    (`freeda_core/policy.py:33-40`), so `policy.is_side_effect` is False and it
    needs no approval.
- **Design.** One shared collector, one thin read-only adapter — Option A.
  - `freeda_core/sysinfo.py` (new): the readers (`read_pressure`,
    `read_compressed_bytes`, `read_gpu`, `read_thermal`, `read_battery`,
    `read_fan`, `read_disk_usage`, `read_top_processes`), the machine constants
    (`CHIP`, `HOST`, `LOGICAL`, `GROUPS`, `HAS_ISMC`, `DATA_VOLUME`), a one-shot
    `snapshot(sections=None, top_processes=5)` that returns the panel's metrics as
    JSON (CPU and net/disk rates measured over `SAMPLE_SECONDS`), and
    `enabled()` keyed on `FREEDA_SYSTEM_TOOL`.
  - `system_tools.py` (new): `SystemDiagnosticsTool(BaseTool)`, name
    `system_diagnostics`, class-attribute `parameters`, `execute` returns
    `ToolResult.text(json.dumps(snapshot))`. Arguments: `sections` (subset of
    `cpu, memory, disk, network, gpu, thermal, battery, fan, processes`) and
    `top_processes` (default 5, capped at 20). Unknown sections and a non-list
    `sections` are errors.
  - `freeda.py` now aliases the readers from `freeda_core.sysinfo` instead of
    carrying its own copy, so the panel and the tool read the same figures. The 1 s
    poll loop is unchanged; `_read_top_processes` keeps its four-row default for
    the panel.
- **Plan (executed).**
  1. `freeda_core/sysinfo.py` — collectors + `snapshot` + `enabled`.
  2. `system_tools.py` — the adapter.
  3. `agent.py` — `from system_tools import SystemDiagnosticsTool` (`:60`) and
     `from freeda_core import sysinfo` (`:36`); registered with
     `if sysinfo.enabled(): ordered.append(SystemDiagnosticsTool())` right after
     the `app` block (`:215`). Off means unregistered, so no mode's toolset changes.
  4. `freeda.py` — `from freeda_core import sysinfo as _sysinfo`; the collector
     block replaced by aliases; the now-unused `DATA_VOLUME`, `import platform`
     and `import shutil` removed.
  5. `context.py` `DEFAULT_MODE_TOOL_NAMES` and `freeda_tools.json`: the name
     added to the `chat` and `plan` allowlists (chat 55 → 56, plan 56 → 57);
     `work`/`terminal` are `"*"`; `code` stays `[]`. Tool metadata added under
     `tools.system_diagnostics`.
  6. `tests/test_system_diagnostics.py` — 16 tests, scripted host (no live shell).
  7. Decision record 0132, this entry, a `docs/CHANGELOG.md` line.
- **Acceptance.** A reviewer can: run `FREEDA_SYSTEM_TOOL=1 python -c` to see the
  tool registered and returning real figures; confirm the flag-off toolset is
  byte-identical (the tool is absent); confirm the panel's `_read_*` names are the
  `freeda_core.sysinfo` functions; confirm an unknown section and a non-list
  `sections` return errors; confirm no approval card is produced.
- **Open questions / UNKNOWN.**
  - The two orphaned standalone widgets (`system_widget.py`, `metrics_widget.py`)
    still carry their own copies. They are not live and were left untouched;
    retiring them is the `docs/REPOCLEANUP.md:35` item, now easier because the
    shared collector exists. **Owner choice.**
  - Live desktop verification is **UNKNOWN**: the change is on branch
    `feat/system-diagnostics`, which the running desktop/bridge do not load, so no
    restart would exercise it yet (see the change report).
  - Whether `research`/`review` should also expose the tool (it is read-only) is
    **owner choice**; it is only in `chat`/`plan` today.

### 2026-11-30 — `github` / `github_write` (GitHub tool) [status: planned]

- **Goal.** Let Freeda read and act on GitHub (repositories, pull requests,
  issues, Actions) from commands the owner gives, finely enough to inspect and
  make small, reviewed changes.
- **Evidence (verified 2026-11-30, commit `b601131`).**
  - pyclaw ships **no git tool**. Its tool modules
    (`.venv/lib/python3.12/site-packages/pyclaw/agents/tools/`) contain no `*git*`
    module, and a search for `class .*Git.*Tool` in pyclaw matched only
    non-tool files (`infra/update_check.py`, `security/exec_approval.py`,
    `agents/skills/runner.py`, `cli/commands/ops_cmd.py`).
  - The repository already has the plumbing:
    - `gitkit.GitError` (`gitkit.py:36`), `gitkit.Repo` (`gitkit.py:76`) — local
      git (`status`, `log`, `branches`, `worktrees`, `show`, `diff`, `stage`,
      `commit`, `switch`, `fetch`).
    - `gitkit.GitHub` (`gitkit.py:454`) — a `gh` CLI wrapper: `auth` (`:501`),
      `repo` (`:513`), `repos` (`:520`), `prs` (`:527`), `pr` (`:538`),
      `pr_diff` (`:555`), `issues` (`:559`), `issue` (`:570`), `runs` (`:580`),
      `run_failed_log` (`:585`), `create_pr` (`:591`), `comment` (`:602`),
      `create_issue` (`:609`). Its own docstring states the contract:
      *"Reads freely; writes (comment, create) only when a person clicked."*
    - `gitkit.GitApiMixin` (`gitkit.py:779`) — the shared RPC surface for local
      git: `git_status` (`:808`), `git_log` (`:811`), `git_branches` (`:814`),
      `git_worktrees` (`:817`), `git_show` (`:820`), `git_diff` (`:823`),
      `git_stage` (`:826`), `git_unstage` (`:829`), `git_commit` (`:832`),
      `git_switch` (`:835`), `git_fetch` (`:838`), `git_ai` (`:841`).
    - `github.Api(gitkit.GitApiMixin)` (`github.py:48`) — the **GitHub app**
      window's JS-facing API. Its page calls the mixin's `git_*` methods directly
      (`github.py:547`, `:561-563`) and adds its own
      `boot`/`repos`/`overview`/`prs`/`issues`/`ai`/write methods
      (`github.py:90-279`) on top of `gitkit.GitHub`.
    - The app is registered as `github` in `apps.py:53`
      (`script: "github.py"`; the launcher map in `freeda.py:2466`), and the IDE
      mixes the same `gitkit.GitApiMixin` (`ide.py:32`), so the mixin plus
      `gitkit.GitHub` is the one surface both front ends share.
    - `github.py:33` runs `import webview` at module top level, so importing the
      app pulls a GUI toolkit. A tool that must run windowless depends on
      `gitkit` and must **not** import `github`.
  - The only tool-shaped git piece today is `freeda_core.codetools.GitStatusTool`
    (`freeda_core/codetools.py:324`): read-only, `git status` only, code mode.
  - `gh` is installed and authenticated: `gh --version` → 2.97.0;
    `gh auth status` → logged in to github.com, token scopes
    `repo`, `workflow`, `gist`, `read:org` (token value not recorded here).
- **Design (clarified 2026-11-30).** The tool drives the **same surface the
  `github.py` app already drives**: local git through `gitkit.GitApiMixin` /
  `gitkit.Repo`, and GitHub through `gitkit.GitHub`. One code path, two front
  ends — the app window for a person, this tool for the model — so the two can
  never diverge. New actions are added to `gitkit` (or `GitApiMixin`), not to a
  parallel module.

  Two tools, split by **side effect** (not by backend): `github` is read-only,
  `github_write` changes a working tree or posts to GitHub. Names are an owner
  choice; `git` / `git_write` is the alternative now that local git is in scope.

  **Action inventory** — every action maps to a method that already exists:

  | Tool | Action | Source method |
  | --- | --- | --- |
  | `github` | `local_status` / `local_log` / `local_branches` / `local_worktrees` | `git_status` `:808`, `git_log` `:811`, `git_branches` `:814`, `git_worktrees` `:817` |
  | | `local_show` / `local_diff` / `local_ai` | `git_show` `:820`, `git_diff` `:823`, `git_ai` `:841` |
  | | `auth` / `repos` / `repo` | `GitHub.auth` `:501`, `repos` `:520`, `repo` `:513` |
  | | `prs` / `pr` / `pr_diff` | `GitHub.prs` `:527`, `pr` `:538`, `pr_diff` `:555` |
  | | `issues` / `issue` / `runs` / `run_log` | `GitHub.issues` `:559`, `issue` `:570`, `runs` `:580`, `run_failed_log` `:585` |
  | `github_write` | `stage` / `unstage` / `commit` | `git_stage` `:826`, `git_unstage` `:829`, `git_commit` `:832` |
  | | `switch` / `fetch` | `git_switch` `:835`, `git_fetch` `:838` |
  | | `create_pr` / `comment` / `create_issue` | `GitHub.create_pr` `:591`, `comment` `:602`, `create_issue` `:609` |

  - Every `github_write` action builds an `ApprovalRequest` (kind
    `github_write`, the exact command/args in `code`, slug and action in `meta`)
    and runs only if the broker approves. Deny or no sink → nothing runs. A
    tainted run may propose but never execute a write (root `AGENTS.md` §7).
  - `fetch` is the only local action that changes remote-tracking refs (it
    fetches from the network), so it lives in `github_write`. `local_ai` is a
    read that calls the model and returns text only.
  - Arguments (shared): `action` (enum), `repo` (`owner/name`), `n`, `state`,
    `kind`, `title`, `body`, `base`, `head`, `draft`, `labels`, `run_id`,
    `paths`, `message`, `name`, `create`, `sha`, `staged`, `limit`, optional
    `root`. A missing `repo` resolves from the project folder with
    `GitHub.slug_for(root)` (`gitkit.py:488`).
  - Validate the slug with `GitHub.check_slug` (`gitkit.py:496`); map
    `gitkit.GitError` to `ToolResult.text(..., is_error=True)`.
  - Deliberately **excluded**: merge, close/reopen, delete, releases, push,
    pull, reset/clean/rebase. `gitkit` has no such methods by design
    (`gitkit.py:1-6`); adding one is its own destructive-action decision.
- **Modes / where it runs (verified 2026-11-30).**
  - `work` and `terminal` are `"*"` (`freeda_tools.json:139-140`), so the tool
    is available there.
  - `chat` / `plan` are explicit lists (`freeda_tools.json:24-138`); add the
    tool only if the owner wants it there.
  - **`code` is `[]`** (`freeda_tools.json:141`), and `context.combined_tools`
    returns `NATIVE_CODE_TOOLS` only when `FREEDA_CODE_NATIVE=1`, else `[]`
    (`context.py:630-634`); the flag defaults to `0`
    (`freeda_core/coding_agents/__init__.py:36`). So a PyClaw tool is **not
    attached in code mode** by default — the code window runs the backend's own
    tools. To reach it, pick one:
    (a) add `github` / `github_write` to `NATIVE_CODE_TOOLS`
    (`context.py:151-169`) and run native code mode;
    (b) expose the same calls as a `freeda git` CLI any backend can shell out to
    (`freeda-cli/freeda_cli.py:32`, `:302`);
    (c) leave code mode to the backend's own shell and `gh`.
    **Owner choice.**
- **Plan.**
  1. Add `github_tools.py` with `GitHubTool(BaseTool)` and
     `GitHubWriteTool(BaseTool)`: thin adapters over the existing methods in the
     table. Use a small host that subclasses `gitkit.GitApiMixin` for local
     actions and `gitkit.GitHub()` for platform actions. Do **not** import
     `github` (module-level `import webview`, `github.py:33`).
  2. Register both in `agent.py` beside `status_tools` (import near `:59`,
     `ordered.extend([...])` near `:246`). For native code mode, also add their
     names to `NATIVE_CODE_TOOLS` (`context.py:151-169`) — only if route (a) is
     chosen.
  3. Gate: register only when `FREEDA_GITHUB_TOOL` is on (default `0`), and set
     the mode lists in `freeda_tools.json` (and `ui.code.tools`) to match the
     route chosen above. Under the assumed route (b), add a `git` subcommand to
     `freeda-cli/freeda_cli.py` (subparsers `:32`, dispatch in `main` `:302`)
     that calls the same adapter, so code mode reaches it through the shell.
  4. Tests in `tests/test_github_tools.py`: a scripted fake `gh` on `PATH` and a
     throwaway repo under a temp dir (root `AGENTS.md` §8). Read actions parse;
     each write asks for approval and does nothing when denied; a bad slug, an
     unknown action and a path escape are errors; output carries no token.
  5. Decision record for the read/write split, the flag and the code-mode route,
     plus a `docs/CHANGELOG.md` entry when it ships.
  6. Verify against a baseline the owner runs:
     `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- **Flags.** `FREEDA_GITHUB_TOOL` (default `0`): when off, nothing is
  registered, so the flag-off path is provably unchanged (root `AGENTS.md` §7).
  The alternative is the always-on `status_tools` pattern with mode gating and
  approval only; the owner decides.
- **Assumed defaults (owner to confirm; the live question could not be asked).**
  - Code mode goes through route **(b)**: a `freeda git` subcommand that calls
    the same adapters, so the current OpenCode backend can use it today without
    switching to native code mode.
  - Tool names stay `github` / `github_write`; rename to `git` / `git_write`
    only if the owner prefers.
  - `chat` / `plan` are **not** added for now (smallest surface).
- **Acceptance.** A reviewer can: list repos, PRs and local status from a
  command; see a GitHub write and a local commit each open an approval card with
  the exact command; confirm a denied write made no network call and left the
  tree unchanged; confirm an invalid slug and an unknown action return errors;
  confirm no token appears in any result; confirm the flag-off path is unchanged.
- **Open questions / UNKNOWN.**
  - **Resolved 2026-11-30 — "the GitHub app".** The owner means **our own
    `github.py` app** and local **git** (the two things in this repository), not
    the GitHub Desktop GUI and not the pyclaw tool set. So the tool targets the
    pieces those already use (`gitkit.GitApiMixin`, `gitkit.Repo`,
    `gitkit.GitHub`), and the app window stays the human front end over the same
    surface.
  - Which modes expose `github` / `github_write` is **owner choice**: they work
    in `work` / `terminal` now; `chat` / `plan` and the code-mode route
    (a)/(b)/(c) above are undecided.
  - Whether the new `kind="github_write"` renders correctly on the desktop and
    phone approval cards is **UNKNOWN** (not exercised).
  - The action set beyond the methods in the table is **UNKNOWN**; new actions
    need new `gitkit` methods first, and a destructive one needs its own
    decision.

### 2026-12-05 — `media` (add `tv_state`) [status: shipped]

- **Goal.** Answer "is the TV on, awake and actually being used?" from a chat
  turn, without waking it or playing anything, and without trusting a media
  session's `playing` flag alone.
- **Evidence (verified 2026-12-05 on the live set).**
  - One adb shell round trip returns `mWakefulness`, `Display Power`,
    `mLastUserActivityTime`, `mScreenState`/`mBrightnessState`,
    `mCurrentFocus` and `media_session` in 0.57 s.
  - Android counts only remote/key input as user activity, so media playback is
    judged separately by resampling `position` after an in-shell `sleep 2`
    (total 2.7 s).
  - YouTube on the set reported `state=3` (playing) at position 67343 for
    16 minutes; the second sample was also 67343. Positions are milliseconds,
    so the check uses a ≥500 ms delta.
  - adb cannot see the panel's backlight or the selected HDMI input.
- **Design.** `freeda_cli_tv.tv_state()` runs the probe, `parse_state()` (pure)
  turns the transcript into a dict, and `state_text()` renders the tool reply.
  Verdicts: `on_and_in_use`, `on_and_stalled`, `on_idle`, `on_screensaver`,
  `on_unknown_activity`, `asleep`, `off_or_unreachable`, `unknown`; idle = no
  remote input for 5 minutes and no advancing media. `media(action="tv_state")`
  calls the CLI lazily (same `_tv_module` path as `device=tv`) and is read-only.
  `freeda tv state [--json]` exposes it in the terminal.
- **Acceptance.** Advancing playback → in use; frozen playback → stalled;
  recent input without media → in use; old input without media → idle; doze or
  screen off → asleep; unreachable → `off_or_unreachable` (never "off" for
  certain); a failed probe → `unknown`; the active session wins over a
  background one; the tool reports probe failure without claiming success.
  Tests: `tests/test_tv_state.py` (canned `dumpsys` transcripts, no adb) and
  `tests/test_media_control_tv.py`.
- **Notes / UNKNOWN.** `media` is a side-effect tool in `freeda_core/policy.py`,
  so `tv_state` inherits that class and is unavailable in read-only modes; no
  policy change was made. HDMI-CEC `mPowerStatus` is vendor-specific and is not
  used. Watching a different HDMI input while the box is awake is **UNKNOWN**.

### 2026-12-05 — `media` (add `device=tv`) [status: shipped]

- **Goal.** Let a chat turn send radio/music/video to the Freeda TV, not only to
  the device the user is talking from, without a separate CLI call.
- **Evidence (verified 2026-12-05, commit `61775a0`).**
  - The `media` tool is `media_control_tool.MediaControlTool` (`name = "media"`);
    its target was `surface.active()`, so it only ever played on the *asking*
    surface.
  - The TV controls already exist in the CLI: `freeda_cli_tv.play_target`
    (`freeda-cli/freeda_cli_tv.py:469`), `play_radio` (`:498`), `stop` (`:385`),
    `SCHEME_BY_KIND` (`:37`). Nothing outside `freeda-cli/` imported them
    (`grep -rn freeda_cli_tv` → none).
  - Lazy-CLI-import precedent: `brains._usage_probe_module` (`brains.py:1630`).
- **Design.** A new optional `device` parameter (`enum ["here","tv"]`, default
  `here`). Only `play` and `stop`/`off`/`close` use it; read actions
  (link/info/history/genres) ignore it. With `device=tv`: `kind=radio` →
  `play_radio(query)`, `kind=music` → `play_target("music", …)`,
  `kind=video|movie` → `play_target("video", …)`, `stop` → `stop()`. The TV
  module is imported lazily (`_tv_module`, adding `freeda-cli` to `sys.path`) and
  its stdout is captured so the tool returns one line. No new flag; the default
  path is unchanged.
- **Acceptance.** `device=tv, action=play, kind=music, query=…` calls
  `play_target("music", …)` and returns a "Freeda TV" line; an unsupported kind
  is refused; an unreachable TV reports rather than claiming success; a turn
  without `device` never imports the TV module (regression test). Tests:
  `tests/test_media_control_tv.py`.
- **Open questions / UNKNOWN.**
  - Live TV playback through the tool is **UNKNOWN** (no real TV/adb in tests;
    the unit tests fake `freeda_cli_tv`).
  - Whether the TV path should require the owner principal explicitly is
    **UNKNOWN**; the tool's existing mode/principal gating is unchanged.

### 2026-12-05 — `notifications` [status: shipped]

- **Goal.** Let Freeda set, edit and delete the owner's notifications, which the
  improved workspace's Home view shows in its Notifications widget.
- **Evidence (verified 2026-12-05, commit `ebc9893`).**
  - The Home widget already exists with demo rows and client-side
    filter/mark-read/dismiss JS (`workspace_home.html:917-1068`, `:2451-2520`).
  - `home_html()` returns static HTML rendered in an iframe (`workspace.py:6201`,
    `:4415`), so data is injected server-side.
  - Store pattern: `freeda_core/status.py` (owner-only JSON, `paths.write_private`
    0600/0700, redacted). Tool pattern: `status_tools.py`, registered in
    `agent.py:246`, mode-gated by `freeda_tools.json`.
- **Design.** `notifications` (`notifications_tools.NotificationsTool`) over
  `freeda_core/notifications.py`: actions `add|edit|delete|mark_read|clear|list`,
  owner only, stored at `<home>/principals/owner/notifications.json`. Added to
  `freeda_tools.json` (chat mode; `work`/`terminal` via `*`).
  `workspace.home_html()` renders `<!--FREEDA_NOTIFICATIONS-->` and
  `<!--FREEDA_NOTIF_BADGE-->` from the store.
- **Acceptance.** Add via the tool → the Home widget shows the row and the unread
  badge; edit/delete update/remove it; a non-owner is refused. Tests:
  `tests/test_notifications.py`, the Home test in `tests/test_workspace_improved.py`.
- **Open items / UNKNOWN.** The widget's own dismiss / mark-all-read buttons are
  client-side only and do not persist to the store yet (deleting/marking read is
  via the tool). Wiring them back through the iframe to the bridge is a follow-up.

### 2026-12-05 — `notifications` widget persistence [status: shipped]

- **Goal.** Make the Home Notifications widget's dismiss / mark-all-read persist
  to the store, not just the DOM.
- **Evidence (verified 2026-12-05, commit `c620499`).** The Home page is a
  `srcdoc` iframe (`workspace_improvements.html:884`, `:1838-1864`) with no bridge
  of its own; the widget JS acted on the DOM only.
- **Design.** The widget posts `{freeda:'notifications', action, id}` to the
  parent; the host listens and calls owner-only
  `WorkspaceApi.notifications_delete` / `notifications_mark_read` /
  `notifications_mark_all_read`, then re-renders from `home_html`. Rows carry
  `data-notif-id`; `freeda_core.notifications` gains `mark_all_read`.
- **Acceptance.** Dismiss a row or "Mark all read" in the widget → the store
  changes and the re-rendered widget reflects it (rows and badge). Tests:
  `tests/test_notifications.py`, `tests/test_workspace_improved.py`.
- **Open items / UNKNOWN.** Live behaviour in the workspace is unverified until
  exercised on screen (no UI here).

### 2026-12-05 — `notifications` in the acting modes [status: shipped]

- **Goal.** Make the tool available in the modes the owner uses, without letting
  it into the read-only ones.
- **Evidence (verified 2026-12-05, commit `c58f06b`).** Mode → tool mapping is
  `freeda_tools.json` + `context.DEFAULT_MODE_TOOL_NAMES`; `research`/`review` are
  read-only (`policy.py:82-86`) but `is_side_effect("notifications")` was False.
- **Design.** Added to `plan` (config + defaults) and `chat` (defaults); present
  in `work`/`terminal` (`*`) and `voice` (chat copy). Added `"notifications"` to
  `SIDE_EFFECT_PATTERNS` so it is blocked in `research`/`review`. Not added to
  `guest`/`ambient` (isolation/unattended) or `code` (code backend owns its
  tools).
- **Acceptance.** `context.combined_tools({"chat"|"plan"|"work"})` offers it;
  `combined_tools({"chat","research"})` does not. Test: `test_new_modes.py`.
- **Open items / UNKNOWN.** None.

### 2026-12-05 — `reminders` [status: shipped]

- **Goal.** Let Freeda set, edit, snooze and complete the owner's reminders, each
  with a due date, shown on the Home view's Reminders widget.
- **Evidence (verified 2026-12-05, commits `2eca314`, `94cc149`).** The Home
  Reminders widget already exists with demo rows and client-side snooze/check-off
  (`workspace_home.html:970-1080`, `:2421-2507`); the notifications feature
  (0150/0151) is the template.
- **Design.** `reminders_tools.RemindersTool` over `freeda_core/reminders.py`
  (`<home>/principals/owner/reminders.json`): actions add/edit/delete/done/undo/
  snooze/list; due from ISO 8601, epoch, or `in_minutes`. Modes: chat/plan +
  `work`/`terminal` via `*`; side-effect (blocked in read-only modes).
  `home_html()` renders `<!--FREEDA_REMINDERS-->` / `<!--FREEDA_REMINDERS_BADGE-->`;
  the widget posts `{freeda:'reminders', ...}` and the host calls
  `WorkspaceApi.reminders_add/done/undo/snooze/delete`.
- **Acceptance.** Add a reminder via the tool → the widget shows it with its date;
  check it off / snooze it → the store changes. Tests: `tests/test_reminders.py`,
  the Reminders tests in `tests/test_workspace_improved.py`.
- **Open items / UNKNOWN.** Firing a Python event on a due reminder / new
  notification is a plan only (`docs/REMINDER_EVENTS_PLAN.md`). Live behaviour in
  the workspace is unverified until exercised on screen.
- **Change (2026-12-16, decision 0210).** A reminder now stores a
  `duration_minutes` block (default **and minimum 15**) so the Home agenda shows a
  time range; `add`/`edit` accept it. Tests: `tests/test_reminders.py`,
  `tests/test_calendar.py`.

### 2026-12-05 — `calendar` (+ Home Calendar & Meetings widget) [status: shipped]

- **Goal.** One agenda the owner can read and edit: events in a store, plus the
  reminders and task deadlines already kept by their own tools, shown in the Home
  Calendar & Meetings widget.
- **Evidence (verified 2026-12-05, commit `28941fb`).** The widget was three
  hard-coded demo meetings and a `3 today` badge (`workspace_home.html`); no
  calendar backend existed (`grep -rli calendar` found no store). Reminders and
  tasks already expose `items()` and due epochs, so the calendar reads them
  instead of copying them.
- **Design.** `calendar_tools.CalendarTool` over `freeda_core/calendar.py`
  (0600 `<home>/principals/owner/calendar.json`, `FREEDA_CALENDAR_PATH`
  override). Actions: add/edit/delete/today/upcoming/list; times from ISO 8601,
  `YYYY-MM-DD`, `HH:MM`, epoch, or `in_minutes`/`in_hours`/`in_days`.
  `agenda(start,end)` merges events + undone reminders + open tasks with a due
  time in range, sorted by time (`include_reminders`/`include_tasks` can opt
  out). Modes: chat + plan (voice copies chat; work/terminal allow all);
  side-effect class in `freeda_core/policy.py`. `home_html()` renders
  `FREEDA_CALENDAR`, `FREEDA_CALENDAR_BADGE` and `FREEDA_CALENDAR_DATE`; event
  rows keep a Prep Brief button when they have notes and a delete control, while
  reminder/task rows stay read-only and are managed in their own widgets. The
  widget posts `{freeda:'calendar', ...}`; the host calls
  `WorkspaceApi.calendar_add/calendar_delete`.
- **Modes (reminders included).** Verified with `agent.select_tools`:
  reminders/calendar are offered in chat, plan, voice, work and terminal; they
  are absent from research/review (read-only, policy-blocked), guest/ambient
  (tool-less) and code (empty allowlist). Pinned by `tests/test_calendar.py`.
- **Acceptance.** An event added by the tool renders in today's agenda with its
  time; a due reminder and a task deadline appear in the same list; the widget's
  add/delete reach the store. Tests: `tests/test_calendar.py` (14), the two
  calendar tests in `tests/test_workspace_improved.py`.
- **Open items / UNKNOWN.** No external sync (Google/CalDAV) and no ICS import;
  recurring events are not modelled; attendees/Join are not modelled (the demo
  Join/Confirm controls were removed rather than left dead). Due-item Python
  events remain unbuilt (`docs/REMINDER_EVENTS_PLAN.md`).
- **Change (2026-12-16, decision 0210).** Tasks and reminders now occupy a
  calendar **block**: `freeda_core/tasks.py` and `freeda_core/reminders.py` store
  a `duration_minutes` (minimum 15), `agenda()` sets each row's
  `end = start + block`, and a task's detail line reads
  `cadence · goal · note · owner` — so every drawn row has a title, time and
  details like a meeting. Tests: `tests/test_calendar.py` (block + detail),
  `tests/test_tasks.py`, `tests/test_reminders.py`.

### 2026-12-15 — `google_calendar` read layer → `calendar source=google` + Home widget [status: shipped]

- **Goal.** Read the owner's Google Calendar into the same "common place" as local
  and Outlook: the `calendar` tool (`source=google`, and `all`) and the Home
  Calendar & Meetings widget. Read-only — never writes back to Google (CAL2 §5).
- **Design.** New `google_calendar.py` (`fetch_events` / `events_text`; rows
  `{id, subject, start, end, all_day, location, meet}`; `primary` calendar,
  `singleEvents=True`, `orderBy='startTime'`; never raises). `gmail_client` gains
  `CALENDAR_SCOPES` / `ALL_SCOPES`, `calendar_scopes_ok` / `calendar_configured` /
  `calendar_setup_hint`, `build_calendar_service()`, and `authorize(scopes=…)`;
  `auth` requests both scopes. The Calendar scope is separate from Gmail's, so a
  Gmail-only token keeps working. `calendar_tools` gains `source=google`; Google
  writes are refused. `workspace.py` merges Google rows (kind `google`, rose chip)
  in `_calendar_html`, with `WorkspaceApi.google_calendar_refresh()`; the host's
  calendar refresh calls both refreshers.
- **Gate.** `FREEDA_GOOGLE_CALENDAR` (default off); owner-only; read-only (no
  approval card, like any read). Flag off → no Google rows; `all` = local + Outlook.
- **Tests.** `tests/test_google_calendar.py` (**18**). Live read **UNKNOWN** — needs
  the Calendar API enabled and `python gmail_client.py auth` (re-consent).
- **Open items.** CalDAV, Google writes, multiple calendars, the Meet Join tie-in
  (CAL5).

### 2026-12-05 — `task_planner` (+ Home tasks widget) [status: shipped]

- **Goal.** One place for the owner's goals (product/project/personal, with
  deadlines) and the tasks tied to them — daily, weekly, monthly or one-off,
  assigned to `me` or `freeda` — shown and managed in the Home "PLAN FOR TODAY"
  card on the improved workspace.
- **Evidence (verified 2026-12-05, commit `4196c82`).** The card was demo markup
  (`workspace_home.html`, five fake Freeda tasks + three personal ones, filter
  tabs hard-coded to `All (8)`/`Freeda (5)`/`Me (3)`); the reminders widget
  (decision 0153) is the template for a store + tool + markers + postMessage
  bridge.
- **Design.** `task_planner_tools.TaskPlannerTool` over `freeda_core/tasks.py`
  (one 0600 file `<home>/principals/owner/tasks.json` with `goals` and `tasks`).
  Actions: add/edit/delete/done/undo/assign/list + add_goal/edit_goal/
  delete_goal/goals; due from ISO 8601, `YYYY-MM-DD`, `HH:MM`, epoch, or
  `in_days`/`in_hours`/`in_minutes`. Completing a recurring task rolls its due
  forward (one day / seven days / same day next month, clamped) and keeps it
  open; a one-off closes. Deleting a goal unlinks its tasks. Modes: chat + plan
  (voice copies chat; `work`/`terminal` allow all); side-effect class in
  `freeda_core/policy.py`, so read-only modes never offer it. `home_html()`
  renders `FREEDA_GOALS`, `FREEDA_TASKS_FREEDA`, `FREEDA_TASKS_ME` and the count
  markers; the widget posts `{freeda:'tasks', ...}` and the host calls
  `WorkspaceApi.tasks_add/done/undo/assign/delete/tasks_goal_add/tasks_goal_delete`.
- **Acceptance.** A task added by the tool renders in its group with its date or
  cadence; the widget's add/complete/assign/delete/goal actions reach the store.
  Tests: `tests/test_tasks.py` (18), the two task tests in
  `tests/test_workspace_improved.py`.
- **Open items / UNKNOWN.** Due-task Python events are not built (see
  `docs/REMINDER_EVENTS_PLAN.md`; `freeda_core.tasks.due(now)` is the reader).
  Sub-tasks, dependencies and per-task cost estimates are not modelled — the
  demo card's `$` chips were dropped rather than faked. Live on-screen behaviour
  is unverified until the workspace is exercised. The task card is Home-only;
  there is no phone view yet.

### 2026-12-16 — `task_planner` AK5 extension [status: shipped]

- **Goal.** Let the existing owner-only planner link tasks to AK5 tickets and, when
  explicitly enabled, operate Freeda's AK5 worker queue without a new tool or mode.
- **Evidence (checked on `feat/task-planner-enhancements`, based on `df32ce7`).**
  `TaskPlannerTool._run` is the existing action dispatcher; `freeda_core.tasks.add`
  and `edit` write the owner's private task store; `workspace._tasks_html` renders
  that store; `mobile_bridge._career_loop` is the daily-loop precedent. `command -v
  ak5` returned no executable, so no live AK5 behavior was verified.
- **Design.** `FREEDA_AK5` (default `0`) gates the new `task_planner` actions
  `board`, `ticket`, `next`, `claim`, `heartbeat`, `release`, `submit`, `delegate`,
  `block`, `link`, and `unlink`. `freeda_core.ak5` calls the documented CLI with
  argument arrays (no shell), bounds calls, redacts output, maps exit codes and stages
  deliverables under the owner's private state directory. Task links are optional
  strings in the existing task record. Home shows linked ticket badges and a
  read-only count card. The bridge's `_pm_loop` writes a private daily digest and
  emits one notice after the configured hour. AK5 descriptions/results are untrusted
  data. The worker integration never exposes a human verdict.
- **Gate and owner boundary.** Existing task actions remain available with the flag
  off; AK5 actions return an off hint. All actions remain owner-only. AK5 credentials
  stay with AK5. No AK5 login, profile registration, service start or restart was done.
- **Verification (2026-12-16).** `tests/test_ak5.py` (**32 passed**): flag/env parsing;
  the CLI adapter's off / missing-CLI / exit-code / untrusted-output paths; deliverable
  staging; board counts (stages, counts object, unknown schema, off); the daily
  briefing (before/after the hour, once-a-day, off); the gated `task_planner`
  board/link/unlink actions; the store's ticket field and validation; the Home board
  card and ticket badge; and the flag-off path. Full suite **1,608 passed, 5 failed**
  (the same five pre-existing). Live AK5 commands were **not** run (`ak5` is not
  installed here); a live worker-profile check remains open.
- **Decisions.** 0199 grounds the plan; 0201 defers the human verdict because the local
  approval broker does not provide a distinct AK5 human credential.
- **Open questions / UNKNOWN.** The exact AK5 2.x JSON output shape and live command
  compatibility; AK0 worker setup; an auditable human approval mechanism for AK4.

## 4. Grounding log (2026-11-30, commit `b601131`)

Commands and observations behind the evidence above; re-run before relying on a
line number, because line numbers drift.

- `.venv/bin/python -c "import pyclaw; print(pyclaw.__file__)"` → the installed
  package under `.venv/lib/python3.12/site-packages/pyclaw/`.
- `ls .venv/lib/python3.12/site-packages/pyclaw/agents/tools/` → no `*git*`
  module (file/fs/exec/patch/process/web/browser/memory/session/social/tts/
  office).
- `grep -rn "^class BaseTool" .venv/.../pyclaw/agents/tools/` →
  `base.py:11`; `file_tools.py:8` imports and re-exports it.
- `grep -nE "^class (Repo|GitHub|GitApiMixin|GitError)" gitkit.py` →
  36, 76, 454, 779.
- `grep -nE "^class Api" github.py` → `48`.
- `grep -n "^import webview" github.py` → `33` (module-level GUI import);
  `grep -n "GitApiMixin" ide.py` → `32`; `grep -n '"github": {' apps.py` → `53`;
  `grep -n '"github": "github.py"' freeda.py` → `2466`.
- `freeda_tools.json`: `work` / `terminal` → `"*"` (`:139-140`), `code` → `[]`
  (`:141`).
- `grep -nE "def combined_tools|if \"code\" in modes|NATIVE_CODE_TOOLS" context.py`
  → `618`, `630`, `151`; the code branch returns `NATIVE_CODE_TOOLS` only when
  `code_native()`, else `[]` (`context.py:630-634`).
- `grep -nF 'FREEDA_CODE_NATIVE", "0"' freeda_core/coding_agents/__init__.py` →
  `:36` (default `0`).
- `grep -nE "def main|add_subparsers" freeda-cli/freeda_cli.py` → `302`, `32`
  (a `freeda git` subcommand is possible).
- `grep -nE "^class (GitStatusTool|CodePatchTool)" freeda_core/codetools.py` →
  324, 345.
- `grep -nE "from status_tools import|StatusSetTool\(\), StatusGetTool\(\)" agent.py`
  → 59, 246.
- `grep -nE "TOOLS_CONFIG_NAME|def reload_tool_config" context.py` → 250, 458.
- `grep -nE "^class ApprovalRequest|def request\(|^def request_approval" approvals.py`
  → 55, 156, 337; `grep -n "BROKER.request" freeda_core/codetools.py` → 437.
- `freeda_tools.json` `modes`: `work` → `"*"`, `terminal` → `"*"`, `chat` and
  `plan` → explicit lists, `code` → `[]`.
- `gh --version` → 2.97.0; `gh auth status` → logged in, scopes `repo`,
  `workflow`, `gist`, `read:org` (token masked).

Line numbers above are from the working tree on 2026-11-30. That tree also had
**unrelated uncommitted edits** (`workspace.py`, `workspace-improved.py`,
`code_backend.py`, `freeda_sessions.py`, `local_qwen_client.py`, the three
`freeda_core/coding_agents/*.py`) that this document does not describe.
