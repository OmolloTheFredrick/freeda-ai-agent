# 0037: Native code mode — C4 worktree isolation and the single approved re-run

- Date: 2026-11-24
- Status: accepted
- Source: spec §22; owner's C4 brief; decisions 0035/0036 (both deferred it)

## Question

C4 closes the two safety gaps left after C3: a `code_task` still edited the
selected folder in place, and a policy-denied action (`needs_approval`) stopped
the task with no way to proceed. The questions were (1) how to isolate a task's
edits without changing C3 behaviour, and (2) how to re-run after a denial
without silently widening the grant.

## Finding

- **The tree lock and the jail already assume one working directory.** `code_task`
  keys its one-task-per-tree lock on `os.path.realpath(code_backend.folder())`
  and `freeda_core/codetools.ProjectRoot` jails every direct tool to that root.
  Both compose cleanly with a git worktree: a worktree is a real directory with
  its own checked-out HEAD, so the same jail and the same per-directory lock
  apply, and the lock keeps serialising a second task on the *original* tree
  because the key is still the selected folder.
- **The adapters all hard-coded the folder.** `CodexAgent.run` and
  `CopilotAgent.run` used `code_backend.workdir()`; `OpenCodeAgent.run` used
  `code_backend.folder() or os.getcwd()`. None read the task, so a worktree
  could not be reached without a task-level override.
- **A denial is already recorded, not acted on.** C3 stores the first denied
  tool in `turn.denied` (Codex) / `turn.denied` (Copilot) and surfaces it as
  `needs_approval`. Nothing re-runs it (decision 0036, consequence).
- **The grant is authoritative and must stay so.** `AgentGrant.allows` checks
  the grant and every ancestor, so a re-run must not rebuild a wider grant;
  widening has to be a narrow, explicit, single-tool exception.

## Consequence

- **`isolation` stays opt-in.** `code_task` takes `isolation` (`inplace`
  default, `worktree`). With `worktree`, `code_task` creates a temp worktree of
  the selected folder at HEAD on a `freeda/ct-<id>` branch
  (`code_task_tools._worktree_add`), runs the adapters with that path as their
  cwd, and reports the diff. A clean worktree is removed; one that changed is
  kept and its path/branch/diff are returned so the owner can review and merge.
  A non-git folder refuses (`JailError`) rather than editing the real tree. The
  default is unchanged, so C3 behaviour, the tests and the flag-0 path are
  untouched.
- **`CodeTask.cwd`.** The three adapters use `task.cwd` when set and fall back
  to `code_backend.workdir()`/`folder()` otherwise, so an unset cwd is exactly
  the old behaviour.
- **One approved re-run.** After the candidate loop, if the task is still at
  `needs_approval`, `_maybe_rerun` asks the owner once (a UI sink must exist)
  whether to re-run allowing the denied tool. On approval the task is re-run
  **once** with `approved_tools=(tool,)`; the adapters (Codex `_decide`, Copilot
  `_on_permission`) approve exactly that tool and nothing else — the grant is
  otherwise still authoritative. The re-run is refused when a tool that can
  change the tree already ran (`task.mutated`, from `MUTATION_MARKERS`) and is
  never attempted twice (`task.rerun`).
- **Copilot's seven unhandled kinds stay default-deny** even if named in
  `approved_tools`, because the default-deny check runs first (spec 22.4).
- **Audit.** `code_task_end` records `rerun`, `approved_tools` and whether a
  worktree was used; `code_task_start` records the requested `isolation`.
- Tests: `tests/test_code_native_c4.py` (15) — worktree keep/remove/refuse,
  folder untouched, the approved re-run widening only the denied tool, no-UI
  and mutated-tree skips, at-most-once, the adapter-level bypass, and unchanged
  inplace/flag-0 payloads. `pytest` 668 passed (was 653); `eval_memory` 41/41;
  `eval_recall` 11/11.
