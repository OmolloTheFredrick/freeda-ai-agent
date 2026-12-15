# Freeda Home — Gmail Inbox Widget (implementation plan)

- Date: 2026-12-11 · Revision **0.1 (proposal for review)** · Owner: Fred Omollo
- **Revision r2, 2026-12-14:** adds §12, scoping Outlook rows in the same widget (the widget is Gmail-only today).
- **Status: built 2026-12-11** (decision 0185). This plan turns the Home inbox card from placeholder data into a read-only view of the owner's Gmail. Two deviations, both with the owner's choice: the real list fills the **existing** `email-inbox-card` (in its "Needs a reply" column; §4.4 proposed a new card, but the card became a native widget after this plan was written), and refresh is **pull-based** through the host bridge rather than a server-side background thread (§4.3), since the Home iframe has no server→page push. The card's Folders/Categories/Filters columns and their toggles are left in place. See decision 0185 and `IMPLEMENTATION_PLAN.md`.
- Basis: the read-only investigation on 2026-12-11 (see §3). The Gmail read path already exists and is configured on the owner's machine.
- Companion documents: `docs/TOOLS.md` (the `email`/`gmail` tool entries), `docs/REMINDER_EVENTS_PLAN.md` (the event-hook pattern), `docs/CALENDAR_PLAN.md` and `docs/TASK_PLANNER_PLAN.md` (Home-widget precedents).
- Authority: this plan overrides nothing. Where it disagrees with the code, **the code wins** — verify and record the finding in `docs/decisions/`.

## 1. Goal
Make the Home **inbox card** show the owner's real Gmail — sender, subject, snippet and age for the newest unread threads — refreshed on demand, **without** blocking Home and **without** new authority. Off by default behind a flag. Sending and mailbox changes stay where they are: in the chat, on the approval card.

## 2. Success criteria
1. Home shows the newest N inbox threads (default 5): sender, subject, snippet, relative age.
2. A **Refresh** action updates the list; Home never blocks on the network.
3. Gmail not configured or offline → a setup/empty hint, never an error; Home still renders.
4. All rendered text is HTML-escaped; only metadata (no message bodies) is shown.
5. Flag off → the Home page is unchanged (regression test).
6. Tests use a scripted fake Gmail service; no live call in the suite.

## 3. Current state (evidence)
**The card is a mock.**
- `workspace_home.html` → `toolResponses.inbox` returns hardcoded threads (~line 1711).
- `activateTurn()` (~line 1752) renders that mock into `#activeTurnCard`.
- Triggers: the hero chip `data-prompt="Summarize my inbox"` (~line 383), the `/inbox` slash item (~line 1677), and the "Email Inbox & Jira" telemetry link (~line 2727).

**The Home widget pattern (to copy).**
- `WorkspaceApi.home_html()` in `workspace.py` (~line 6743) fills `<!--FREEDA_*-->` markers in `workspace_home.html`.
- `_notifications_html()` (`workspace.py` ~line 4471) is the closest template: rows + unread count, HTML-escaped, `_relative_age`.
- The notifications card markup: `<article id="notifications-widget-card">` with `<!--FREEDA_NOTIF_BADGE-->` and `<!--FREEDA_NOTIFICATIONS-->`.
- The Home view is an iframe with `srcdoc` and **no bridge**; actions go by `postMessage` to the host, which handles them in `workspace_improvements.html` (~line 1869) via `bridgeCall(...)`.

**The Gmail read path (already there, configured).**
- `gmail_client.build_service()` (~line 243), `profile()` (~256), `is_configured()` (~142), token at `~/.freeda/gmail_token.json` (mode 0600), `SCOPES = [".../gmail.modify"]` (~48). `is_configured()` returned **True** on 2026-12-11 (local check, no network).
- Read precedent: `recent_updates.EmailSource.fetch` does `messages().list(userId="me", q=EMAIL_NEEDS_ACTION_QUERY, maxResults=N)` then `messages().get(..., format="metadata", metadataHeaders=[From,Subject,Date])`. Its `EMAIL_NEEDS_ACTION_QUERY` (~line 43) is `in:inbox is:unread -category:promotions -category:social newer_than:14d`.
- Tools: `email_tool.EmailTool` (the single email surface; registered in `agent.py` ~line 210) and `gmail_tool.GmailTool` (name `gmail`). Reading is immediate; only `send`/`reply`/`apply` raise an approval card.

**Tests.**
- Fake Gmail service pattern: `tests/test_career_inbox.py` (`_Exec`/`_Messages`/`_Users`).
- Home-widget tests: `tests/test_workspace_improved.py` (`home_html` tests ~line 409+); `tests/test_recent_updates.py` exists.

## 4. Design

### 4.1 Flag
`FREEDA_HOME_INBOX`, default **off** (the repo's flags-default-off rule). The feature is inert when unset.

### 4.2 Read layer — new `gmail_inbox.py` (top level, beside `gmail_client.py`)
- `available() -> bool` — `gmail_client.is_configured()`.
- `setup_hint() -> str` — delegates to `gmail_client.setup_hint()`.
- `items(limit=5, query=None, *, service=None) -> list[dict]` — list + metadata get; returns `{id, sender, subject, snippet, when}`; never raises (returns `[]` and a reason on failure). `service` is injectable for tests.
- Refactor `recent_updates.EmailSource.fetch` to call `gmail_inbox.items(...)`, so there is one implementation.

### 4.3 Server render — `workspace.py`
- `_gmail_inbox_html() -> tuple[str, int]` mirroring `_notifications_html()`: escaped rows, `_relative_age`, a per-row link to `https://mail.google.com/mail/u/0/#inbox/<id>`, and a "Connect Gmail" note when `setup_hint()` is non-empty.
- `home_html()` replaces `<!--FREEDA_INBOX-->` and `<!--FREEDA_INBOX_BADGE-->` (with `""` when the flag is off).
- **Non-blocking:** `home_html()` renders from a module cache `_INBOX_CACHE` (`{at, rows}`) with a TTL (default 120 s). On a cold or stale cache it renders "Loading…" and starts a background refresh thread; the page re-renders when fresh rows land.

### 4.4 Widget markup — `workspace_home.html`
A new `<article id="inbox-widget-card">` beside Notifications, with a badge `<!--FREEDA_INBOX_BADGE-->`, a list container `<!--FREEDA_INBOX-->`, a **Refresh** button, and an empty / `not configured` state.

### 4.5 Refresh and actions
- Refresh → `notifyInbox('refresh')` → `postMessage({freeda:'inbox', action:'refresh'})` → the host handler (`workspace_improvements.html`) → `bridgeCall('inbox_refresh')` → `WorkspaceApi.inbox_refresh()` (flag + configured guarded) refreshes the cache in the background and re-renders `home_html`.
- Row click → **open the thread in Gmail** (a plain link) for v1. (In-app read is a possible later step, via a chat turn "read message `<id>`".)

### 4.6 Which mail
Default `in:inbox is:unread`, newest first, capped at N. The needs-action heuristic is an alternative — see §8.

## 5. Files to change
| File | Change |
| --- | --- |
| `gmail_inbox.py` *(new)* | the read layer (`available`, `setup_hint`, `items`) |
| `recent_updates.py` | `EmailSource.fetch` calls `gmail_inbox.items` |
| `workspace.py` | `_gmail_inbox_html`, `_INBOX_CACHE`, the marker replacement in `home_html`, `WorkspaceApi.inbox_refresh` |
| `workspace_home.html` | the inbox card + markers + Refresh + empty state |
| `workspace_improvements.html` | the `inbox` branch in the message handler |
| `tests/test_home_inbox.py` *(new)* | the read layer and the render, with a fake service |
| `tests/test_workspace_improved.py` | `home_html` shows the inbox only with the flag on; the handler wires `inbox_refresh` |

## 6. Approval, privacy, security
- **Read-only; no approval card.** Reading/searching is immediate per `gmail_tool`; this feature never sends or changes mail, so it adds no card.
- **Owner-only; metadata only.** Rendered into the owner's Home; sender/subject/snippet, no bodies. Everything HTML-escaped. No message content in logs or audit rows. No secrets printed (the token path only).
- **Scope.** Keep `gmail.modify` (already granted), or narrow to `gmail.readonly` with a one-time re-auth — see §8.
- **Flag off = unchanged.** A regression test asserts the flag-off Home is unchanged.

## 7. Tests (planned)
- `tests/test_home_inbox.py`: a fake service → `items()` returns rows; `home_html` with the flag on shows them; a subject containing `<script>` is escaped; unconfigured → the setup hint; the cache TTL; flag off → no marker and no badge; `inbox_refresh` is a no-op when off.
- `tests/test_workspace_improved.py`: the host handler accepts `msg.freeda !== 'inbox'` and calls `bridgeCall('inbox_refresh')`.
- No live Gmail call in the suite (scripted `service=`, as in `tests/test_career_inbox.py`).

## 8. Open decisions (owner)
1. **Filter:** newest unread (`in:inbox is:unread`) or the needs-action heuristic (`EMAIL_NEEDS_ACTION_QUERY`)?
2. **Count:** how many rows (default 5)?
3. **Row click:** open Gmail, or read in-app?
4. **Scope:** keep `gmail.modify`, or narrow to `gmail.readonly` (needs re-auth)?
5. **Triggers:** convert the hero chip, the `/inbox` slash item and the telemetry link — all three, or just the hero chip?
6. **Flag name:** `FREEDA_HOME_INBOX` (proposed).

Resolved 2026-12-11 (0185): 1 → **newest unread** (`in:inbox is:unread`); 2 → **5**;
3 → **open the thread in Gmail**; 4 → **keep `gmail.modify`** (no re-auth); 5 → the
hero chip / `/inbox` slash item / telemetry link keep their existing mock popups —
only the card is converted; 6 → **`FREEDA_HOME_INBOX`** (default off).

## 9. Risks and UNKNOWNs
- **Latency and quota** on Home open: unmeasured (no network call was made). Mitigated by the TTL cache and the background thread.
- **Discovery-document build cost:** `gmail_client.build_service()` builds once per process (cached); the first call can be slow, and the background thread absorbs it.
- **`home_html` is synchronous** and runs on the UI thread — it must never call Gmail directly (the cache rule in §4.3).
- **UNKNOWN:** whether the `/inbox` mock is referenced anywhere not seen yet; grep `toolResponses` and `activateTurn(` before editing.
- **UNKNOWN:** whether the owner wants this at all versus only Option A (chat-driven). §8 covers it.

## 10. How to verify (planned)
```
PYTHONPATH=. .venv/bin/python -m pytest tests/test_home_inbox.py tests/test_workspace_improved.py -q
FREEDA_HOME_INBOX=1 PYTHONPATH=. .venv/bin/python -m workspace-improved   # Home shows the inbox card
```
Then the owner restarts the desktop workspace; since the mobile bridge loads `workspace.py`, restart the bridge too.

## 11. What this is not
Not a mailbox manager. No send, archive, label or reply from Home — those stay in the chat behind the approval card (`email_tool` / `gmail_tool`). Not a change to the `gmail` tool itself.

## 12. Outlook in the Home inbox (scope, 2026-12-14)

- Status: **scope only — nothing built.** Extends the shipped Gmail widget
  (decision 0185). Where it disagrees with the code, the code wins.
- Basis: the owner asked whether the Home email widget pulls Outlook (it does
  **not** — §12.1) and to scope merging Outlook rows into it.

### 12.1 Current state (evidence)

- The widget is **Gmail-only**: `_gmail_inbox_html()` (`workspace.py:4565-4600`)
  renders rows from `_INBOX_CACHE`, filled by `_inbox_cache_fetch()` →
  `gmail_inbox.fetch()` (`:4603-4612`); markers `<!--FREEDA_INBOX{,_BADGE,_MODE,_REFRESH}-->`
  (`:6914-6918`); Refresh → `WorkspaceApi.inbox_refresh()` (`:6978-6994`, Gmail only).
- Rows are `{id, sender, subject, snippet, when, ts}` (`gmail_inbox.fetch`,
  `gmail_inbox.py:84-88`) and are rendered **Gmail-specific** — a
  `mail.google.com` link and a blue dot (`_inbox_rows_html`, `workspace.py:4536-4562`).
- **Outlook in the Home view is the calendar only** (`_outlook_calendar_state/_fetch/_row`,
  `workspace.py:4615-4650`); no Outlook **mail** path exists in `workspace.py`.
- Outlook mail **is** available read-only via `m365_session`/`m365_mail`:
  `o365_search_mail {folder, since, until, limit}` returns elements with
  `email_id, from_name, from_email, subject, body_preview, local_timestamp,
  is_read, web_link, outlook_url` (verified 2026-12-14).

### 12.2 Design

- **Gate:** show Outlook rows only when `FREEDA_HOME_INBOX` **and**
  `FREEDA_OFFICE_365` are both on; optionally a dedicated sub-flag
  `FREEDA_HOME_INBOX_OUTLOOK` (default off) so the merge is opt-in on its own
  (decision §12.5 q1). Flag off → the widget is exactly today's Gmail view.
- **Read layer `outlook_inbox.py`** (new, beside `gmail_inbox.py`):
  `available()` (Office 365 ready via `m365_session.gate()`), `setup_hint()`,
  and `fetch(limit, *, session=None) -> (rows, error)` → `o365_search_mail
  {folder: "inbox", limit: K}`, filtered to `is_read == False`, newest first by
  `local_timestamp`, capped at N. Rows normalise to
  `{id, sender, subject, snippet, when, ts, source: "outlook", url}`. Never raises.
- **Unified rows:** add `source` to every row and make `_inbox_rows_html`
  source-aware — Gmail → `mail.google.com` + blue dot; **Outlook →
  `outlook_url`/`web_link` + a violet "Outlook" chip** (mirror the calendar's
  `outlook` chip, `workspace.py:4816`).
- **Cache:** `_OUTLOOK_INBOX_CACHE` (TTL 120 s) mirroring `_OUTLOOK_CAL_CACHE`;
  `_gmail_inbox_html` merges the two lists; `inbox_refresh()` refreshes both; the
  badge shows the combined unread count (decision §12.5 q2).
- **Privacy:** owner-only, metadata only (sender/subject/snippet/age), HTML-escaped,
  no bodies; taint unchanged.

### 12.3 Files to change

| File | Change |
| --- | --- |
| `outlook_inbox.py` *(new)* | Outlook inbox read layer (`available`, `setup_hint`, `fetch`) |
| `workspace.py` | `_OUTLOOK_INBOX_CACHE`; merge into `_gmail_inbox_html`; source-aware `_inbox_rows_html`; `inbox_refresh` refreshes both |
| `workspace_home.html` | the Outlook chip class (if not already present) |
| `tests/test_home_inbox.py` | fake Gmail + fake Outlook; the flag matrix |
| `docs/TOOLS.md`, a decision record, `docs/CHANGELOG.md` | when it ships |

### 12.4 Phases

- **H1** — `outlook_inbox.py` read layer + a scripted-fake test (no live call).
- **H2** — merge into the widget + the chip + `inbox_refresh`; the flag matrix.
- **H3** — decision record, `docs/TOOLS.md`, CHANGELOG.
- **H4** — **live**: with both flags on, the widget shows merged rows.

### 12.5 Open decisions (owner)

1. **Gate:** `FREEDA_OFFICE_365` presence, or a dedicated `FREEDA_HOME_INBOX_OUTLOOK`?
2. **Badge:** one combined unread total, or per-source?
3. **Order:** interleave Gmail + Outlook by time, or Gmail block then Outlook block?
4. **Count:** N total (default 5), or N per source?
5. **Link:** `outlook_url` vs `web_link` — confirm the field before building.
6. **Folders:** inbox only (exclude `deleteditems`/`junk`)?

### 12.6 Risks and UNKNOWNs

- **Latency:** the first Outlook read spawns the office-connect MCP server
  (~1–2 s); the 120 s cache absorbs it, but a cold widget open may show
  "Loading…". `home_html()` must keep rendering from the cache only.
- **Graph KQL `isRead` support is UNKNOWN** — filter `is_read` client-side over a
  bounded list instead of relying on KQL.
- **Large unread backlog** (the inbox had ~460 unread on 2026-12-14): cap N and
  sort newest first.
- **Owner-only** — Outlook mail is private; no non-owner path.
- **Field name:** verify `web_link` vs `outlook_url` for the row link.

### 12.7 How to verify (planned)

```
PYTHONPATH=. .venv/bin/python -m pytest tests/test_home_inbox.py -q
```
Then with `FREEDA_HOME_INBOX=1 FREEDA_OFFICE_365=1` (and the sub-flag, if added):
the Home inbox shows Gmail and Outlook rows, each with its source chip; with the
flag off the widget is unchanged. The owner restarts the desktop workspace and the
mobile bridge (both load `workspace.py`).

### 12.8 What this is not

Not a mailbox manager (no send/archive/reply from Home), not a change to the
`email`/`gmail`/Outlook tools, and not write-back. It reuses the existing
read-only Outlook transport.

## 13. Expandable inbox: 5 in mini, "Show More" to a scrollable 15 (scope, 2026-12-14)

- Status: **scope only — nothing built.** Builds on §12 (Outlook merged in). Where
  it disagrees with the code, the code wins.
- Basis: the owner asked the inbox widget to show **5** of the latest unread/new
  messages from **all** inboxes, with a **"Show More"** button that expands to a
  **scrollable 15**.

### 13.1 Current state (evidence)

- The widget renders rows server-side into `<!--FREEDA_INBOX-->` inside
  `#inbox-reply-live` (`workspace_home.html:663`), with `#inbox-state`
  (`data-mode`/`data-refresh`, `:666`). `_gmail_inbox_html` returns
  `{mode, badge, rows, refresh}` and `_inbox_rows_html` builds one `<a>` per row.
- Both sources fetch **`_INBOX_LIMIT = 5`** (`workspace.py`), merged, time-sorted,
  and the badge is the combined count (≤10 today). So the card already shows ~5
  **per source**, not 5 **in total**.
- The live/demo switch and Refresh are pure client JS
  (`workspace_home.html:3278-3306`): `#inbox-reply-demo` is hidden, `#inbox-reply-live`
  shown, and Refresh posts `{freeda:'inbox', action:'refresh'}` to the host (the
  iframe has **no read bridge**; the host re-renders `home_html`).

### 13.2 Design

- **One merged list, not per-source blocks.** Fetch up to **15 per source**
  (`_INBOX_FETCH = 15`), merge Gmail + Outlook, sort by time desc, cap **15**
  (`_INBOX_EXPANDED = 15`). This gives "5 of the latest across all inboxes" in
  mini, and the newest 15 when expanded.
- **Render all 15 up front; hide the tail client-side.** Rows with index ≥
  `_INBOX_PREVIEW` (**5**) carry a class `inbox-extra` (hidden by default). No
  network call on expand — it keeps the "Home never blocks" rule (§4.3).
- **"Show More" button** at the bottom of the live body, via a new marker
  `<!--FREEDA_INBOX_MORE-->` (filled with the button when rows > 5, else `""`).
  Clicking it reveals `.inbox-extra`, adds `inbox-expanded` to `#inbox-reply-live`
  (a `max-height` + `overflow-y:auto` scroll region), and toggles the label to
  "Show less" with `aria-expanded`.
- **"unread/new" = unread, newest first** (today's query). The alternative —
  include the newest **read** mail too — is §13.5 q2.
- **Badge:** the count of unread rows shown (≤15), as today. A true unread total
  (`o365_unread_counts` + Gmail labels) is §13.5 q3.

### 13.3 Files to change

| File | Change |
| --- | --- |
| `workspace.py` | `_INBOX_PREVIEW`/`_INBOX_EXPANDED`/`_INBOX_FETCH`; cap the merged list; tag rows ≥ preview as `inbox-extra`; fill `<!--FREEDA_INBOX_MORE-->` in `home_html` |
| `workspace_home.html` | the `<!--FREEDA_INBOX_MORE-->` container under `#inbox-reply-live`; the Show More/less toggle JS; `.inbox-extra` + `inbox-expanded` CSS |
| `tests/test_home_inbox.py` | >5 renders hidden extras + the button; ≤5 renders none; the 15 cap; the toggle hook strings |

No change to `gmail_inbox.py`/`outlook_inbox.py` (only their callers' limits), and
no host/bridge change.

### 13.4 Phases

- **E1** — render 15, hide the tail, the `FREEDA_INBOX_MORE` marker; tests.
- **E2** — the toggle JS + CSS; the string-hook test (as `test_workspace_improved.py` does).
- **E3** — decision record + CHANGELOG.
- **E4** — **live**: Home shows 5; "Show More" expands to a scrollable 15.

### 13.5 Open decisions (owner)

1. **Counts:** 5 preview / 15 expanded (proposed)?
2. **"unread/new":** unread only, or include the newest **read** mail too?
3. **Badge:** the count of rows shown, or the true unread total?
4. **Fetch:** 15 per source, or more so a chatty mailbox does not crowd the other?
5. **Collapse:** a two-way "Show less", or one-way expand?
6. **Persistence:** remember the expanded state across a Home re-render, or reset to 5?

### 13.6 Risks and UNKNOWNs

- **Layout:** the scrollable `max-height` must not disturb the card's
  "Needs a reply" column or its Folders/Categories/Filters toggles.
- **Fetch cost:** 15 per source on each 120 s refresh (Office's first call ~1–2 s,
  cached) — bounded and off the UI thread.
- **Re-render resets the state:** a host `home_html` re-render (e.g. after a
  refresh) re-creates the widget, so the expanded state is lost unless persisted
  (§13.5 q6).
- **UNKNOWN:** whether the owner wants the **read** newest mail included
  (§13.5 q2).

### 13.7 How to verify (planned)

```
PYTHONPATH=. .venv/bin/python -m pytest tests/test_home_inbox.py -q
```
Then live with both flags on: Home shows the newest 5; "Show More" reveals the
newest 15 in a scroll region; the desktop workspace and the mobile bridge are
restarted (both load `workspace.py`).

### 13.8 What this is not

Not pagination or fetch-on-demand (all 15 render up front), not a per-account
filter or search, and not a mailbox manager — it stays read-only metadata.

## 14. A fair merge across inboxes + a reconnect hint (scope, 2026-12-15)

- Status: **built 2026-12-15** (decision 0196). This **deviates from §13.2**
  ("merge, sort by time desc, cap 15"); it supersedes that merge rule.
- Basis: the owner saw the card show only Outlook after re-authorizing Gmail, then
  asked why newer Gmail mail was missing.

### 14.1 Current state (evidence)

- `_gmail_inbox_html` (`workspace.py`) built one flat list, sorted purely by time and
  capped at `_INBOX_EXPANDED = 15`. A live check (2026-12-15) with 15 Gmail + 15
  Outlook unread rows produced **15 Gmail, 0 Outlook**, because every Gmail row was
  newer than every Outlook row.
- `gmail_client.is_configured()` reads the token **file and scopes** only, so a saved
  token with a revoked refresh token still counts as configured; the read then raised
  `FileNotFoundError: no usable Gmail token …` (`authorize(interactive=False)`), shown
  as a raw "Could not read Gmail: …".

### 14.2 Design

- **Interleave the sources.** `_merge_inbox_sources` takes one row per source in turn
  (each source ordered unread-first, newest-first by `_inbox_source_order`) until
  `_INBOX_EXPANDED`, so a chatty inbox cannot hide another's newest mail. One
  non-empty source keeps its own order; the total still caps at 15 and the mini still
  shows the first `_INBOX_PREVIEW`.
- **Name the rejection.** `gmail_client.ReauthRequired` (with `REAUTH_HINT`) separates a
  rejected saved sign-in from a missing token (still `FileNotFoundError`).
  `gmail_inbox.fetch` returns `REAUTH_HINT`, and `gmail_inbox.error_note` renders it
  verbatim as a "reconnect" hint.
- **Label both sources.** Gmail rows now carry a sky "Gmail" chip mirroring the
  violet "Outlook" one, so a mixed list reads at a glance.

### 14.3 Files changed

| File | Change |
| --- | --- |
| `gmail_client.py` | `ReauthRequired`, `REAUTH_HINT`; `authorize(interactive=False)` raises `ReauthRequired` on a rejected refresh |
| `gmail_inbox.py` | `error_note`; `fetch` maps `ReauthRequired` → `REAUTH_HINT`; re-exports `REAUTH_HINT` |
| `workspace.py` | `_inbox_source_order`, `_merge_inbox_sources`; `_gmail_inbox_html` interleaves sources and uses `gmail_inbox.error_note` |
| `tests/test_home_inbox.py` | fair-merge + reconnect-hint tests |
| `tests/test_gmail_auth.py` | a rejected refresh raises `ReauthRequired`; a missing token stays `FileNotFoundError` |

### 14.4 Verification (2026-12-15)

```
PYTHONPATH=. .venv/bin/python -m pytest tests/test_home_inbox.py tests/test_gmail_auth.py -q
```

`tests/test_home_inbox.py` + `tests/test_gmail_auth.py` **42 passed**; full suite
**1,553 passed / 5 failed** (the same five pre-existing). Flag off = unchanged.

### 14.5 What this is not

Not a change to the fetch window or the 15 cap, and not a live re-auth from the card —
the hint still points at `python gmail_client.py auth` on the Mac.

## 15. Periodic Home refresh (2026-12-15)

- Status: **built** (decision 0197).
- Why: the widget caches are pull-based with a 120 s TTL, and `showHome` renders
  Home only once, so an open Home could show stale data indefinitely.

### 15.1 Design

- `workspace_improvements.html` runs `setInterval(refreshHomeIfVisible, 60000)`
  (`HOME_REFRESH_MS`). It returns early unless the Home view is displayed
  (`homeView.style.display !== 'none'`) and the window is not backgrounded
  (`!document.hidden`), so a hidden Home does no work.
- On a tick it re-fetches `home_html` through the existing bridge and swaps the
  iframe, so the 120 s TTL is re-evaluated and a stale cache is pulled. The iframe
  scroll position is restored after the reload.
- No backend change and no flag: this is the desktop workspace page (the Home iframe
  host), not the mobile bridge.

### 15.2 Verification (2026-12-15)

`tests/test_workspace_improved.py` string-hook test
(`test_home_refreshes_on_a_visibility_gated_timer`); full suite **1,555 passed /
5 failed** (the same five pre-existing).

