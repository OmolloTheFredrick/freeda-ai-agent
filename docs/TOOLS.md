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
    - `gitkit.GitApiMixin` (`gitkit.py:779`) — `git_*` methods plus `git_ai`.
    - `github.Api(gitkit.GitApiMixin)` (`github.py:48`) — the existing webview UI
      over the same API.
  - The only tool-shaped git piece today is `freeda_core.codetools.GitStatusTool`
    (`freeda_core/codetools.py:324`): read-only, `git status` only, code mode.
  - `gh` is installed and authenticated: `gh --version` → 2.97.0;
    `gh auth status` → logged in to github.com, token scopes
    `repo`, `workflow`, `gist`, `read:org` (token value not recorded here).
- **Design.** Two tools, so reads and writes can be gated differently and the
  model is told plainly which one can change things.
  - `github` — **read-only** actions mapped to `gitkit.GitHub`:
    `repos`, `repo`, `prs`, `pr`, `pr_diff`, `issues`, `issue`, `runs`,
    `run_log`, `auth`; plus `local_status` / `local_log` via
    `GitApiMixin.git_status` (`gitkit.py:808`) and `git_log` (`:811`).
  - `github_write` — **mutations**: `create_pr`, `comment`, `create_issue`.
    Each builds an `ApprovalRequest` (kind `github_write`, the exact command in
    `code`, slug and action in `meta`) and runs only if the broker approves.
    Deny or no sink → nothing runs. A tainted run may propose but never execute
    a write (root `AGENTS.md` §7).
  - Arguments (shared): `action` (enum), `repo` (`owner/name`), `n`, `state`,
    `kind`, `title`, `body`, `base`, `head`, `draft`, `labels`, `run_id`,
    optional `root`. When `repo` is omitted, resolve it from the project folder
    with `GitHub.slug_for(root)` (`gitkit.py:488`).
  - Validate the slug with `GitHub.check_slug` (`gitkit.py:496`); map
    `gitkit.GitError` to `ToolResult.text(..., is_error=True)`.
  - Deliberately **excluded** for now: merge, close/reopen, delete, releases.
    `gitkit.GitHub` has no such methods today; adding one is its own decision
    because it is destructive.
- **Plan.**
  1. Add `github_tools.py` with `GitHubTool(BaseTool)` and
     `GitHubWriteTool(BaseTool)`, thin adapters over `gitkit.GitHub` (no new
     GitHub logic; reuse the wrapper).
  2. Register both in `agent.py` next to `status_tools` (import near `:59`,
     `ordered.extend([...])` near `:246`).
  3. Gate by mode in `freeda_tools.json`: `work` already gets `"*"`; add
     `github` to `chat`/`plan` only if the owner wants it there. `code` is `[]`,
     so in code mode Freeda uses the shell and `gh` directly instead.
  4. Add `tests/test_github_tools.py` with a scripted fake `gh` on `PATH`
     (root `AGENTS.md` §8): read actions parse; a write asks for approval and
     does nothing when denied; bad slug and unknown action are errors; output
     carries no token.
  5. Write a decision record for the read/write split and the write-approval
     contract, and a `docs/CHANGELOG.md` entry when it ships.
  6. Verify with a baseline the owner runs:
     `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- **Flags.** Design choice still open: register only behind
  `FREEDA_GITHUB_TOOL` (default `0`) so the flag-off path is provably unchanged,
  or follow the always-on pattern of `status_tools` and gate by mode + approval
  only. Root `AGENTS.md` §7 prefers a flag; the owner decides.
- **Acceptance.** A reviewer can: list repos and PRs from a command; see a write
  open an approval card with the exact `gh` command; confirm a denied write made
  no network call; confirm an invalid slug and an unknown action return errors;
  confirm no token appears in any result.
- **Open questions / UNKNOWN.**
  - "The GitHub app" — assumed the **platform** (repos/PRs/issues/Actions) via
    `gh`. Whether the owner means the **GitHub Desktop GUI** is **UNKNOWN**; if
    so, the right home is `apps.py` / `app_tools.py`, not this tool.
  - Which modes should expose `github` / `github_write` — owner choice, not yet
    decided.
  - Whether the new `kind="github_write"` renders correctly on the desktop and
    phone approval cards is **UNKNOWN** (not exercised).
  - The desired action set beyond the twelve `gitkit.GitHub` methods is
    **UNKNOWN**; new actions need new wrapper methods first.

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