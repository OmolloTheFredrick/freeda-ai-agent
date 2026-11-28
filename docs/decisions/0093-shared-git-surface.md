# 0093: one git surface behind the IDE and the GitHub app

- Date: 2026-11-28
- Status: accepted
- Source: owner — "I've added some new ide, workspace and github app
  improvements. Apply the patch to the workspace, and make sure the github.py
  and ide.py work with your code. Fix if any errors."

## Question
The owner's new `ide.py` and `github.py` both read the same repository (status,
history, branches, worktrees, diffs) and both need the same safe write verbs
(stage, unstage, commit, switch, fetch) plus Freeda one-shots. Should each app
carry its own git plumbing, and how does the IDE reach it from inside the
workspace's iframe?

## Finding
- `ide.py` runs embedded in `workspace.py`: its page calls `ide_call()` through
  the `FreedaIDEHost` proxy (`workspace.py:1009`), and the workspace accepts only
  the names in `WorkspaceApi._IDE_METHODS` (`workspace.py:7335`), then dispatches
  to `ide.Api` (`workspace.py:7371`). A git method missing from that frozenset is
  a dead button with no error in the page.
- `github.py` is a standalone app (`github.Api`, `main()`); it has no iframe
  host and no allowlist, so it can expose the same methods directly.
- Both classes can share one implementation: `gitkit.GitApiMixin`
  (`gitkit.py:770`) needs only `self.root` and returns `{"ok": …}` for every
  method, never raises. `ide.Api` already subclasses it (`ide.py:66`);
  `github.Api` does too (`github.py:48`).
- The shared module deliberately has no push, pull, reset, clean or rebase;
  writes are stage/unstage/commit/switch/fetch only, with argument lists (no
  shell) and validated refs, shas and paths.

## Decision
- Keep one git surface: `gitkit.GitApiMixin` for both apps, with `gitkit.Repo`
  for local git and `gitkit.GitHub` for `gh`. The IDE and the GitHub app call the
  same methods, so their status, history and diff cannot disagree.
- Add every `git_*` method to `WorkspaceApi._IDE_METHODS` (`git_status`,
  `git_log`, `git_branches`, `git_worktrees`, `git_show`, `git_diff`,
  `git_stage`, `git_unstage`, `git_commit`, `git_switch`, `git_fetch`,
  `git_ai`), plus `new_file` and `set_root`, which the new IDE page uses.
- Register `github` in `apps.APPS` (`apps.py:51`) so Freeda's `app` tool can
  open, focus, close and report it by the same registry as Jira and the media
  players. It starts as its own process; no presenter or second controller.
- Tests keep the three parts in step: every mixin `git_*` is allowlisted, every
  `call('…')` in the IDE page is allowlisted *and* real, every `call('…')` in
  the GitHub page is a real `Api` method, and both apps read a temp repository
  identically.

## Consequence
- `FREEDA_APP_TOOL` stays the only gate for the tool; with the flag off the
  toolset is unchanged. The GitHub window itself is reachable from its script,
  exactly like the other standalone apps.
- The app owns no GitHub token: reads and writes go through the owner's `gh`
  login. The only writes in the page are comment, create pull request and create
  issue, each behind an explicit click.
- `github.py` and `ide.py` are no longer UI prototypes; the README run table
  lists them and the app-control plan records the GitHub row.
- Suite 986 -> **994** (seven new tests in `tests/test_git_apps.py`, one registry
  assertion in `tests/test_app_tool.py`). No flag-off behaviour changed.

## Status
confirmed — the new tests pass against a temp git repository; the IDE page and
the GitHub page were rendered to strings and every `call('…')` name resolves.