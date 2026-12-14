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
