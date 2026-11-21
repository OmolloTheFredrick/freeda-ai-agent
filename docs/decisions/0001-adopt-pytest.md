# 0001: Adopt pytest and a tests/ directory

- Date: 2026-11-21
- Status: accepted
- Source: spec C11 (Phase 0, task 4)

## Question
The repo has ad-hoc top-level `test_*.py` scripts that print `FAILURES: ...`.
Should new work follow that pattern, or introduce a real test runner?

## Finding
Before this change there was no `pytest.ini`, no `tests/` directory and no
`requirements-dev.txt`. Existing checks (`test_media_history.py`,
`test_telegram_bridge.py`, `test_opencode_permissions.py`, `test_jira.py`, ...)
are hand-rolled scripts run with `.venv/bin/python <file>`.

## Consequence
New tests live in `tests/` and run with `.venv/bin/python -m pytest`. `pytest`
is a dev-only dependency (`requirements-dev.txt`); the pinned `requirements.txt`
is left untouched. Tests that touch state must use the `freeda_home` fixture so
the real `~/.freeda` is never read or written. The existing scripts stay as they
are and are expected to keep passing.
