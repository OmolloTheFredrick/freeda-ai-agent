# 0130: Improved workspace recovers native project sessions from the canonical log

- Date: 2026-11-30
- Status: accepted
- Source: desktop restart regression; `ImprovedApi.open_project_session()` in `workspace-improved.py`

## Question
Why did the mobile chat restore a failed code turn after restart while the improved desktop workspace showed only the successful/native transcript?

## Finding
The phone reads the canonical code conversation and folds its durable `live_turn` journal into history. Opening a native OpenCode project session in the desktop called `session_transcript()`, synced native rows into the canonical log, then returned the original native page without calling `_recover_lost_turn()`. The latest failed turn also had no canonical user row: `append_turn()` failed before persisting it. `live_turn.recover_turns()` can restore activity only when a matching user row exists, so using that helper alone still left the prompt invisible. The native page ID also kept pagination on the unrecovered path.

## Consequence
After the improved API adopts and syncs a native project session, it adds display-only user rows from failed/stopped journal turns when their prompt is absent, then uses the standard recovery fold to restore activity and the error. It renders the recovered canonical rows and returns the canonical `conv:` session ID so older-message paging uses the same history source. If no canonical rows are available, the original native transcript remains the fallback. All preview-specific behaviour stays in `workspace-improved.py`; the base workspace is not modified for this recovery fix.
