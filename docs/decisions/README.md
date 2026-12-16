# Decision records

One file per decision that changes or grounds the plan. Keep them short.
Format follows the spec: question, finding, consequence.

- `0001-adopt-pytest.md` — C11: pytest + `tests/` becomes the test convention.
- `0071-tokenharbor-deepseek-paid-fallback.md` — use the paid DeepSeek 1017 route only while every TokenHarbor free key is at ≥99%; return to free when any key reopens.
- `0077-changelog-and-live-ui-restarts.md` — keep `docs/CHANGELOG.md` as the change ledger; announce and bound live UI steps; check for a live run before continuing a timed-out turn.
- `0078-prompt-box-own-window.md` — run the launcher as three windows (orb, fan, prompt box) so opening the box never resizes or overlaps the fan; the multi-window launcher is the default, `FREEDA_MINI_SPLIT=0` opts out.
- `0079-recent-updates-base.md` — one "what's new" digest (news, Jira, email, work, banking) behind a source registry, reusing each existing client layer; R1 ships behind `FREEDA_RECENT_UPDATES` (default off).
- `0080-live-notices.md` — banner genuinely new mail, Jira changes and M-PESA transactions; banking is event-driven, mail/Jira polled, the first poll seeds silently; the phone still needs an outside-turn notice handler (R2.1).
- `0081-forwarded-mpesa-notices.md` — M-PESA SMS that arrive by iPhone forwarding also banner: the Messages reader is synced from the notices loop and returns the new references; stale backlog is remembered but kept quiet.
- `0082-bridge-needs-full-disk-access.md` — forwarded-SMS banners need Full Disk Access for the app hosting the bridge (Freeda Terminal), then a relaunch of that app; a bridge-only restart keeps the old grant.
- `0083-banner-identity.md` — banners post through a Freeda bundle interpreter (PyObjC `NSUserNotification`) so they show Freeda's name and icon, with `osascript` as the fallback.
- `0084-banner-portrait-icon.md` — `Freeda.app` (`ai.freeda.mini`) posts the banner first because its icon is Freeda's portrait; the Terminal and Workspace bundles stay as fallbacks.
- `0085-banner-bundles-cover-mini-main-terminal.md` — the notifier covers `Freeda Mini.app` (portrait, `ai.freeda.mini`) and `Freeda.app` (main) before Terminal and Workspace, so all Freeda surfaces deliver and the portrait wins.
- `0116-turn-failure-recovery-actions.md` — proposed shared desktop/mobile recovery UI, with Retry and Continue gated by error type and confirmed process cleanup.
- `0117-turn-ending-scenarios.md` — expands recovery planning to distinguish terminal failures from disconnects, approval/tool waits, persistence/attachment errors, duplicate sends, and post-turn playback.
- `0118-desktop-turn-recovery-status-first.md` — first live PyWebView recovery slice is status-only and opt-in until cleanup is verifiable across backends.
- `0119-shared-mobile-turn-recovery-status.md` — reuse the opt-in recovery snapshot on every desktop/mobile conversation mode and record request-handler exit without claiming process-tree cleanup.
- `0120-workspace-loads-env-at-startup.md` — the standalone workspace window loads the project `.env` itself, so `FREEDA_TURN_RECOVERY_UI` (and other config) need live only in `.env`.
- `0121-ignore-model-less-brain-candidates.md` — skip provider entries that resolve to no model so code mode cannot send invalid references such as `check/` to OpenCode.
- `0122-desktop-turn-recovery-enabled-actions.md` — after a status check confirms the previous desktop turn stopped, the recovery card enables Continue (resume prompt) and Retry (saved prompt) once per turn id; still behind `FREEDA_TURN_RECOVERY_UI`.
- `0123-failed-turn-never-shows-narration.md` — a failed or stopped turn's reply is empty and its narration stays in the fold; a completed turn records its last text as the reply, and a restart waits for any in-process assistant turn.
- `0124-improved-workspace-session-modes.md` — the improved preview remembers a mode per session (`~/.freeda/workspace_session_modes.json`), opens a project's "Default Session" on click, feeds its Session Log from the real bridge log, and answers approvals with the broker's full payload; `workspace.py` is unchanged.
- `0125-improved-workspace-recovery-handover.md` — restyle turn recovery for the improved workspace, restore it on reopened failed sessions, and continue with a handover that checks state before repeating effects after timeouts.
- `0126-mobile-response-actions-and-page-rendering.md` — render mobile assistant answers as formatted page content, add persistent response actions, and show model/time/throughput metadata from history.
- `0127-mobile-user-prompt-actions.md` — add copy and edit controls under mobile user prompts, including recovered live-turn prompts.
- `0128-mobile-chat-recovery-and-question-cards.md` — keep OpenCode prompt persistence compatible with older bridge signatures, refresh the exact live session with visible feedback, and support structured question answers in the mobile approval card.
- `0129-mobile-history-rebuilds-the-full-turn-timeline.md` — rebuild mobile's expandable history from the per-session turn journal so saved reasoning, narration, tool calls, and non-response events match the improved workspace.
- `0130-improved-workspace-opencode-session-recovery.md` — render native OpenCode project sessions from the recovered canonical conversation so restart history and pagination retain failed-turn prompts and progress.
- `0131-c5c-session-listing-blocked-on-w5.md` — C5c rebases code-session listing/adopt/resume onto the W5 unified table, which is not built; wait for W5 task 1 and keep `code_sessions.json` as the native-id map.
- `0132-system-diagnostics-shares-the-panel-collector.md` — the model's `system_diagnostics` tool reads one shared `freeda_core/sysinfo.py` collector, the same one the desktop System panel renders, behind `FREEDA_SYSTEM_TOOL` (default off).
- `0133-media-player-windows-are-normal-windows.md` — the radio, music, video and movie player windows are normal windows (not always-on-top) like the terminal, so they can go behind and come forward; the hub dock chip is unchanged.
- `0134-media-player-close-does-not-hang.md` — the player close buttons defer destroying the pywebview window so its non-daemon JS-bridge thread can return, instead of hanging the process until a Force stop.
- `0135-narration-retention-desktop-slice.md` — the improved workspace keeps every non-final narration part in Thought process instead of dropping it; the mobile/bridge phases of the narration-retention plan remain open.
- `0136-narration-retention-bridge-keeps-trailing-narration.md` — history drops a trailing text block as the answer only when it equals the recorded answer, so trailing narration stays in the fold.
- `0137-mobile-history-recovery-uses-journal-identity.md` — mobile recovery actions use the durable journal id and update the history row they render.
- `0138-mobile-recovery-status-persists-across-refreshes.md` — persist the checked stopped/active recovery state in the turn journal so polling and history reads cannot revert to the failure-time state.
- `0139-android-mobile-orb-chrome-and-recovery-refresh.md` — hide duplicate orb controls in Android before first paint and keep a stopped turn's recovery status stable when another session is active.
- `0140-mobile-orb-and-recovery-state-persistence.md` — force the intended mobile orb layers on and keep a checked recovery state authoritative across delayed journal finishes and refreshes.
- `0141-session-index-readers-and-writers.md` — inventory every reader/writer of `sessions.json`, `code_sessions.json`, `copilot_sessions.json` and `session_principals.json`, plus the (currently inert) `parent` field and the workspace list/adopt/resume path; the W5 pre-check (W0 item b).
- `0142-w5-sessions-store-first-slice.md` — add a per-principal `sessions` table (`freeda_core/sessions_store.py`) behind `FREEDA_SESSIONS_V2` (default off) as the first slice of W5 task 1; no reader wired yet.
- `0143-home-view-over-centre-column.md` — the Home nav replaces the centre column with `workspace_home.html` as an in-workspace, display-only view (no prompt box), not a separate window.
- `0144-improved-workspace-opens-on-home.md` — the improved workspace shows the Home view by default on start, with the chat one click away.
- `0145-thought-count-follows-the-journal-fold.md` — the desktop's Thought-process step count uses mobile's rule: folded content blocks (reasoning/narration/route/model/notice/session), tools separate, UI-only events not counted, reasoning split at each block boundary.
- `0146-one-step-count-from-the-journal-fold.md` — one canonical step count, computed once in Python (`live_turn.fold_step_count`) and carried on the snapshot as `step_count`; both surfaces read it, the final answer text counts as a step, and the desktop reconciles on finish and on load so a restart matches the phone.
- `0147-media-tool-tv-target.md` — the `media` tool gains an optional `device` parameter (`here` default, `tv`) that routes play/stop to the Freeda TV through the CLI's `freeda_cli_tv` controls; no new flag, default path unchanged.
- `0148-desktop-turn-pill-shows-the-status-label.md` — the desktop turn-status pill shows the bridge's per-phase status label (the same one the phone shows) instead of only Thinking…/Speaking…; the status row stays in the fold, uncounted.
- `0149-mobile-launcher-from-the-html-design.md` — the mobile launcher is the HTML design: `LauncherHome` with five app tokens (Chat/Radio/Video/Movie/Music) fanned around the existing orb face, the design's HUD rings injected into the orb page (state-driven), replacing `LaunchScreen`; on-device alignment is ML4.
- `0150-notifications-tool-and-home-widget.md` — a new owner-only `notifications` tool (add/edit/delete/mark_read/clear/list) over `freeda_core/notifications.py`, and `home_html()` renders the store into the existing Home Notifications widget; the widget's own dismiss/mark-read stay client-side for now.
- `0151-home-notification-actions-persist.md` — the Home widget's dismiss / mark-read now persist: the iframe posts to the host, which calls `WorkspaceApi.notifications_delete/mark_read/mark_all_read` and re-renders the widget; the store gains `mark_all_read`.
- `0152-notifications-tool-modes-and-policy-class.md` — the `notifications` tool is available in chat/plan/work/terminal/voice; it is classified as a side-effect tool so it can never run in the read-only research/review modes; not given to guest/ambient (isolation/unattended) or code (by design).
- `0153-reminders-tool-and-home-widget.md` — a new owner-only `reminders` tool + `freeda_core/reminders.py` (due dates, snooze, done) and the Home Reminders widget renders the store with a working check-off/snooze/add path; firing a Python event is deferred to `docs/REMINDER_EVENTS_PLAN.md`.
- `0154-tv-orb-render-budget.md` — use a lighter, capped canvas render profile only in the TV launcher so the animated orb leaves resources for remote-driven controls; phone and desktop settings stay unchanged.
- `0155-tv-state-tool.md` — `media(action="tv_state")` and `freeda tv state` report whether the TV box is reachable, awake, foreground and actually playing (position sampled twice), with an explicit "panel not observable over adb" limit.
- `0156-hosted-core-h0.md` — H0: `freeda_server.py` runs the bridge's own turn loop headless behind `FREEDA_HOSTED_CORE` (loopback default, no caffeinate/pidfile/Telegram/M-PESA/notice loops, fail closed without a token).
- `0157-task-planner-tool-and-widget.md` — one owner-only store (`freeda_core/tasks.py`) for goals and their `once|daily|weekly|monthly` tasks; the `task_planner` tool manages them and the Home tasks widget renders and edits them (recurrence rolls forward on complete, deleting a goal unlinks its tasks).
- `0158-calendar-tool-and-widget.md` — the `calendar` tool stores events and its agenda merges due reminders and open task deadlines at read time; the Home Calendar & Meetings widget renders and edits it. Reminders/calendar modes verified: writable modes only, never read-only, tool-less or code.
- `0159-opencode-delegation-wait-barrier.md` — keep an OpenCode turn active while recognized delegated task/agent calls are outstanding, journal the wait across surfaces, and resume the same session for synthesis after reports arrive.
- `0160-review-2084f05.md` — review of the delegation-wait commit: it leaves `test_thought_count_matches_the_mobile_journal_rule` red by renaming an event block, and ships the barrier with no tests; proposed fixes (one-line name restore, synthesis-state reset, three fake-stream cases).
- `0161-home-orb-is-the-mini-orb.md` — the Home card's orb is the launcher's mini orb: a new `orbcard` role (`mini_orb.ORBCARD_PAGE`) mounted in an iframe, its document carried base64 in a `data-` attribute so the display-only Home page keeps no textarea.
- `0162-career-ca0-prechecks.md` — CA0 for the career agent: the §2 corrections and every pre-check answered with evidence (owner check, process-global taint, `ephemeral` extraction skip, Exa without a model turn, `brains.health`, notice/phone push, PDF/DOCX import), plus the owner's D1–D10 decisions (D5: fill, review, approve, then submit; LinkedIn/Indeed Easy Apply handled manually).
- `0163-career-ca1-storage.md` — CA1: the owner-only `career/` tree (CV, merged preferences, SQLite job store with canonical-URL and company/title/location dedupe) and the `career_profile` tool behind `FREEDA_CAREER`, one approval card per write.
- `0164-review-9f1bd5b.md` — review of the desktop turn-completion fix: code and tests are sound (39 passed / 3 pre-existing failures in that file; full suite 1,271/6 here), but it reuses decision number 0162 and omits its decisions-index line, so one side must renumber before the branches merge.
- `0165-career-ca2-search-score.md` — CA2: preference-built Exa queries with a tolerant text parser, tainted reads fenced as untrusted, and a no-tools/no-transcript `utility` scorer with a strict JSON contract, route gate and a per-turn taint reset.
- `0166-desktop-turn-completion-reconciles-with-journal.md` — the improved desktop treats a raw OpenCode idle as Finishing, reconciles the session-scoped `live_turn_snapshot` and restores the saved reply before closing; renumbered from 0162, which the career CA0 record owns.
- `0167-career-ca3-daily-briefing.md` — CA3: the idempotent daily run (search → score on `utility` → one briefing), a cooling route recorded instead of spent, one notice pushed to the phones, and the `career_briefing` tool behind `FREEDA_CAREER`.
- `0168-career-ca4-tailoring.md` — CA4: one no-tools drafting call produces `cv.md` and `cover.md` in `applications/<job_id>/`, and a deterministic fact check flags any employer, year, degree, percentage, metric or name absent from the CV before the job is marked tailored.
- `0169-career-ca5-apply.md` — CA5: a narrow Playwright wrapper (no `evaluate`) with an ATS allowlist and LinkedIn/Indeed exclusion drives a two-card apply — fill from approved values only, screenshot, then submit only after card #2 — behind `FREEDA_CAREER_APPLY`.
- `0170-mobile-turn-completion-survives-socket-close.md` — a mobile chat socket close is an uncertain delivery outcome; keep the turn pending and reconcile its saved reply and status from the bridge journal after reconnect.
- `0172-career-ca6-home-widgets.md` — CA6 desktop Home slice: fill the career-briefing-card and add a career-pipeline-card from the job store and daily briefing, with shortlist/dismiss through the Home postMessage path; the mobile card remains open.
- `0173-career-job-sources-link-and-email.md` — CA7 job sources: `career_jobs add_link` fetches and scores a pasted posting, and `from_email` pulls job-board/ATS links from job-alert mail; LinkedIn leads stay manual-apply.
- `0174-career-description-persistence.md` — persist each posting's description (Exa fetch + a `description` column, migrated in place), score from it, add `career_jobs rescore`, and pull the inbox into `daily.run` behind `FREEDA_CAREER_EMAIL`.
- `0175-career-tailor-description-and-check.md` — tailoring passes the stored description into the prompt; the fact check ignores generic cover-letter words and possessives of an allowed/CV word; the first Canonical draft now passes and is `tailored`.
- `0176-career-apply-answers-and-link-match.md` — the apply flow drafts the form's plain-text questions from `cv.md` (fact-checked, sensitive categories refused, dropdowns left to the owner), and link fields match by kind so a LinkedIn-only profile never fills GitHub or Website.
- `0177-career-shortlisted-role-cards.md` — Home renders one briefing-style card per shortlisted/tailored/applied role (appearing when shortlisted); **placement superseded by 0179**.
- `0178-career-role-modal-about-tab.md` — CA8.1: "+ About This Role" opens a modal with a deterministic About tab (`WorkspaceApi.career_role_detail`: identity, score, reasons, draft check, files) served over a postMessage request/response; Generate-insights, Tailored/Apply and the form preview follow.
- `0179-career-shortlisted-cards-in-briefing.md` — the per-role cards render inside `#career-briefing-card` (the separate widget is removed); CA8.3 draft edits stay per-job (master CV untouched) and must pass the fact check before Apply.
- `0180-career-role-modal-reload-fix.md` — the host's post-message `home_html` re-render reloaded the Home iframe and killed the About modal; a read-only `detail` now returns before the re-render.
- `0181-career-role-insights.md` — CA8.2: `insights.py` generates a labelled salary estimate, day-in-the-role, gaps, learn/improve, pros and cons in one `utility`-tier call on click, cached per job in `insights.json`; the role detail carries the cache.
- `0182-career-tailored-tab-edit-apply.md` — CA8.3: the role modal's Tailored tab edits job-local `cv.md`/`cover.md` (master CV untouched), re-checks, and Applies via the existing two-card flow; a flagged edit drops the job back to `shortlisted`.
- `0183-career-form-preview-edit.md` — CA8.4: `career_browser.preview` snapshots the form headlessly and caches it; the modal's Form tab shows editable fields and a Run application that types the owner's overrides through the two-card flow.
- `0184-unified-modes-and-models-config.md` — one committed `freeda.modes.json` owns modes and models (labels, hidden, default, per-mode tier/tools/note, model names); `freeda_tools.json` keeps tool meta, `freeda.config.json` keeps local-server settings; absent file → today's behaviour.
- `0185-home-gmail-inbox-widget.md` — the Home inbox card reads the owner's real Gmail behind `FREEDA_HOME_INBOX` (default off): a new `gmail_inbox` read layer (shared with `recent_updates`), a server-side cache so `home_html` never blocks, and a pull-based Refresh through the host bridge; it reuses the existing card rather than adding a second one.
- `0186-office-connect-installed.md` — the Microsoft 365 prerequisite `office-connect` (0.1.9, Python ≥3.14) is installed isolated via pipx; entry point is `office-connect --keyfile …` (not `serve`), token at `~/.config/office-connect/token.json` (0600, outside `$FREEDA_HOME`); not yet signed in.
- `0187-outlook-mail-in-email-tool.md` — middle path: build the M365 transport once (`mcp_stdio.py` + `m365_session.py`) and wire read-only Outlook into the `email` tool as `account=outlook` (behind `FREEDA_OFFICE_365`, owner-only); writes and a broader `office_365` tool come later on the same session; `mcp` pinned `<2` in the pipx venv.
- `0188-outlook-writes-card-gated.md` — Outlook `send`/`draft`/`reply`/`apply` shipped, each write confirmed on an approval card (like Gmail); `reply` is send-only, `thread` is unsupported (no conversation listing), `profile` uses `o365_check_connection` (office-connect's `o365_get_profile` is broken), and `star`/`unstar` are unsupported.
- `0189-outlook-calendar-in-calendar-tool.md` — the `calendar` tool reads the Microsoft 365 calendars too (`source=local|outlook|all`, default all; `action=calendars`), via a read-only `m365_calendar.py` that renders local-time lines without bodies; the shared M365 gate moved to `m365_session`.
- `0190-outlook-calendar-writes-and-home-widget.md` — Outlook `add`/`edit` with `source=outlook` create/update an M365 event behind an approval card (no delete tool); the Home Calendar widget merges today's Outlook events from a 120 s cache, refreshed via the host bridge.
- `0191-music-player-hls-audio.md` — the music player resolves an audio-only HLS rendition (not the DASH itag-140 stream WKWebView cannot play in a bare `<audio>`), and `resolve_audio` tries the default yt-dlp clients before the SABR-blocked Android config.
- `0193-outlook-mail-in-home-inbox.md` — the Home inbox widget also reads the Outlook inbox (`outlook_inbox.py` over `o365_list_mail`), merged beside Gmail with a violet "Outlook" chip when `FREEDA_HOME_INBOX` and `FREEDA_OFFICE_365` are both on.
- `0194-home-inbox-expandable.md` — the Home inbox lists the newest messages across Gmail + Outlook (unread first, then read), showing 5 with a "Show more" button that expands to a scrollable 15 (state remembered) — read rows dimmed.
- `0195-gmail-read-timeout.md` — Gmail reads are bounded (`AuthorizedHttp` + `httplib2.Http(timeout=20)`, `static_discovery=True`) and retried once, so a stalled socket read no longer fails as "read operation timed out".
- `0196-home-inbox-fair-merge-and-reconnect-hint.md` — the Home inbox interleaves Gmail and Outlook so neither crowds the other off the 15-row cap, and a rejected Gmail sign-in shows a "Gmail needs reconnecting" hint (`gmail_client.ReauthRequired`) instead of a raw read error.
- `0197-home-visibility-gated-refresh.md` — the Home view re-renders every 60 s (`HOME_REFRESH_MS`) only while it is visible and the window is not backgrounded, so the pull-based 120 s caches are re-read; the iframe scroll is preserved and there is no backend scheduler or flag.
- `0198-google-calendar-read.md` — CAL2: a read-only `google_calendar.py` read layer feeds `calendar source=google` and the Home Calendar widget (rose chip), behind `FREEDA_GOOGLE_CALENDAR` (default off); the Calendar scope is separate from Gmail's so a Gmail-only token keeps working, and `auth` now requests both.
- `0199-ak5-project-management-plan.md` — AK0 pre-check: AK5 (PyPI `ak5` 2.0.3, `fritzprix/ak5`) is real; the owner's draft is corrected and grounded as `docs/AK5_PROJECT_MANAGEMENT_PLAN.md` (naming Cora→Freeda, `ak5 up`/`serve --ui` not `ak5 web`, stdio MCP agent verbs not an SSE `/mcp/sse`, repo paths `context.py`/`surface.py`/`mcp_stdio.py`), delivered by extending `task_planner` (no new tool or mode), track AK, behind `FREEDA_AK5` (default off).
- `0200-gmail-ssl-record-layer-failure.md` — the Home inbox Gmail read is serialised (`gmail_inbox._FETCH_LOCK`), rebuilt after a transport error (`gmail_client.reset_service`), batched into one request (`new_batch_http_request`), and a failed read keeps the last good rows, so an SSL "record layer failure" no longer sticks or blanks the card.
- `0201-ak5-human-verdict-boundary.md` — keep the AK5 human verdict outside Freeda's worker integration until a supported approval mechanism can authorize it without granting or storing human credentials. (Renumbered from 0200, which the merged Gmail-fix decision owns.)
- `0202-daily-brief-design.md` — the daily brief is deterministic and generated at 08:00 Africa/Nairobi by a bridge loop from existing readers (approvals + proposals, inbox, calendar, career briefing, yesterday's reflection); delivered as one banner and a Home card, behind `FREEDA_DAILY_BRIEF` (default off).

## Template

```markdown
# <id>: <short title>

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
