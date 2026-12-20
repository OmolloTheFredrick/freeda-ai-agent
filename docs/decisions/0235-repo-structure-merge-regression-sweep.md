# 0235: Repo-structure merge regression sweep

- Date: 2026-12-20
- Status: confirmed
- Source: validation of `feat/ihsan-persona-controlbook` after merging `feat/repo-structure`

## Question

After the repo-structure merge, which full-suite failures were real behaviour regressions and which were stale tests pinning pre-refactor implementation strings?

## Finding

- The launcher icon regression was real. `freeda.py` moved into `app/freeda_app/surfaces`, so `_MINI_APP_ROOT` is now that surfaces directory, while the committed avatar is package data in `app/freeda_app/assets`. `_launcher_face_uri` still looked only beside the surface (`freeda_mini_apps.py`, function at line 364), and `FREEDA_IDENTITY` named a non-existent `freeda-avatar.png` even though the committed file is `freeda-avatar.jpg` (`freeda.py:113`). The Dock identity already knows how to search the surface, package assets and checkout root (`macos_app.py`, `icon_path` at line 113).
- The workspace-preview failures were stale exact-string assertions, not missing behaviour. The bridge asset still renders project transcript items through `renderItems(items, target)`, renders tool rows through `toolCard`, dynamically collects approval fields through `collectApprovalAnswers`, sends them in `resolve_approval`, and routes `approval_request` events to `approvalCard`. The tests pinned older literals such as `renderItems(items)`, `data-approval-field` and a one-line mode/approval dispatch.
- The turn-recovery failure was a stale assertion about the pre-0125 generic continuation. `_continue_prompt` intentionally builds the state-aware handover required by decision 0125: inspect current state, avoid repeating uncertain side effects and include the original request (`wsapi_sessions.py:211-260`).
- The Codex failure was a stale event-order assertion. Codex now emits `prompt_details` before backend text/tool events (`coding_agents/codex.py:98`) so the workspace can expose prompt provenance. The emitted details intentionally do not include `record_text`.
- The packaging metadata was incomplete for the merged layout: `freeda-core` did not declare the `jsonschema` dependency used by the offline Ihsan controlbook validator, and its setuptools package list omitted both `freeda_core.ihsan_demo` and `freeda_core.ihsan_personas` (`core/pyproject.toml`, dependency at line 15 and package list at line 26 after the fix).

## Consequence

- Preserve the newer repo-structure behaviour and update tests to pin its semantics rather than reverting to pre-refactor strings.
- `_launcher_face_uri` now uses `FREEDA_IDENTITY.icon_path()` when available, falls back to the surface/assets/root lookup for partial test doubles, and names the committed `freeda-avatar.jpg` fallback correctly.
- `freeda-core` declares `jsonschema>=4.26.0` and packages `freeda_core.ihsan_demo` plus `freeda_core.ihsan_personas`; a wheel build on 2026-12-20 contained 16 modules in each package and the dependency in its metadata.
- The focused regression files passed after the sweep on 2026-12-20: `tests/test_mini_orb_face_app.py`, `tests/test_workspace_improved.py`, `tests/test_turn_recovery.py` and `tests/test_coding_agents.py` — **99 passed**. Because those six tests now pass, the CI pytest job no longer deselects them. A dry run also showed that plain `uv sync --frozen` installed only the root dev tools (6 packages), so the job now uses `--all-packages` to install the workspace members and their dependencies.
- This does not restart the launcher or workspace. The icon-path fix is not live in any already-running process until the owner restarts that process.
