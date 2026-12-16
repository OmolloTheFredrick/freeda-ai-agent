# Calendar: events, agenda and the Home widget

- Status: **built** — CAL1 (tool + store + widget) shipped 2026-12-05, no flag;
  CAL2 (Google Calendar, read-only) shipped 2026-12-15 (§5); CAL2's CalDAV half and
  CAL3+ are planned. Phase status lives in `docs/IMPLEMENTATION_PLAN.md`.
- Date / revision: 2026-12-05, r1; r2, 2026-12-14 — CAL2 scoped (§5);
  **r3, 2026-12-15 — CAL2 built (§5.11)**
- Owner: Fred
- Basis: "create a calendar tool that works with the calendars widget on the
  homepage. It should reuse task planner, reminders where necessary. Also add
  the reminders tool to all modes." Grounded in the code at commit `28941fb`.
- Companion documents: root `AGENTS.md`, `docs/AGENTS.md`, `docs/TOOLS.md`
  (the tool entry), `docs/decisions/0158-*`, `docs/TASK_PLANNER_PLAN.md`,
  `docs/REMINDER_EVENTS_PLAN.md`, `docs/CHANGELOG.md`,
  `docs/IMPLEMENTATION_PLAN.md`.
- Authority: none over other documents. Where this plan and the code disagree,
  the code wins; record the finding in `docs/decisions/` and mark the deviation.

## 1. What shipped (CAL1)

| Piece | Where | Evidence |
| --- | --- | --- |
| Owner-only event store, 0600 JSON | `freeda_core/calendar.py` | `FREEDA_CALENDAR_PATH`; `paths.write_private` |
| Agenda merges events + due reminders + open task deadlines | `freeda_core/calendar.py` | `agenda()`, `today()`, `upcoming()` |
| Tool (`name="calendar"`) | `calendar_tools.py` | `add/edit/delete/today/upcoming/list` |
| Registration + side-effect class | `agent.py`, `context.py`, `freeda_tools.json`, `freeda_core/policy.py` | chat + plan (voice copies chat; work/terminal allow all) |
| Home widget: agenda rows, badge, date, add form | `workspace_home.html`, `workspace.py` | markers `FREEDA_CALENDAR`, `FREEDA_CALENDAR_BADGE`, `FREEDA_CALENDAR_DATE` |
| Widget actions | `workspace.py` (`calendar_*`), `workspace_improvements.html` | postMessage `freeda: 'calendar'` → `bridgeCall('calendar_*')` |

## 2. Mode coverage (verified, not assumed)

Reminders and the calendar are offered in chat, plan, voice, work and terminal.
They are intentionally absent from `research`/`review` (read-only: policy denies
side-effect tools), `guest`/`ambient` (tool-less) and `code` (empty allowlist; the
code backend runs its own tools). `tests/test_calendar.py` pins this.

## 3. Planned (CAL2+)

- **CAL2 — external sync.** Google Calendar first — **scoped in §5**; then CalDAV;
  pull-only, never a silent write-back.
- **CAL3 — recurrence for events** (weekly standups), mirroring the task
  roll-forward rule.
- **CAL4 — reminders/task events.** Fire the hook described in
  `docs/REMINDER_EVENTS_PLAN.md` when an agenda item is due; the agenda reader is
  the natural join point.
- **CAL5 — Join and prep.** Render `link` as a Join button and generate a prep
  brief from the event's notes plus related tasks/goal.
- **CAL6 — phone glance view** of today's agenda.

## 4. Open questions

1. Should an event's reminder fire at a fixed offset (e.g. 10 minutes) or be an
   explicit field?
2. Whose timezone wins when a synced calendar differs from the Mac's local zone?
3. Should completing a task from the calendar row be allowed, or stay in the
   tasks widget as it is today?

## 5. CAL2 — Google Calendar (scope, 2026-12-14; built 2026-12-15)

- Status: **built 2026-12-15** (decision 0198), read-only. G1–G3 shipped on
  `feat/home-inbox`; G4 (owner re-consent) is the live step. This section expands
  the one-line CAL2 note in §3. Where it disagrees with the code, the code wins;
  verify and record.
- Basis: the owner asked to scope a Google Calendar integration; grounded in the
  code at `main` `a50cb5d`.
- Companion documents: `gmail_client.py` (the existing Google OAuth),
  `m365_calendar.py` (the read-layer template), `docs/decisions/0158-*` (CAL1).

### 5.1 Goal

Merge the owner's **Google Calendar** into the same "common place" as local and
Outlook: the `calendar` tool reads it with `source=google` (and `all`), and the
Home Calendar & Meetings widget shows its rows. **Read-only first** — pull, never
write back to Google (the CAL2 rule).

### 5.2 What already exists (grounding)

- **Google OAuth is already wired for Gmail** in `gmail_client.py`:
  `SCOPES` = `gmail.modify` only (`gmail_client.py:48-50`);
  `client_secret_path()` searches `.secrets/`, `.local/`, `~/.freeda/`
  (`:64-87`); `token_path()` = `~/.freeda/gmail_token.json`, env
  `FREEDA_GMAIL_TOKEN` (`:91-95`); `authorize()` reuses a saved token **only when
  its recorded scopes are a superset of `SCOPES`** (`_scopes_ok`, `:129-148`);
  `build_service()` builds the Gmail v1 client (`:249-252`).
- **The official libraries are installed:** `google-api-python-client==2.202.0`,
  `google-auth`, `google-auth-httplib2`, `google-auth-oauthlib`
  (`requirements.txt`); `import googleapiclient` works in `.venv` (checked
  2026-12-14). No new dependency.
- **The Outlook path is the template:** `m365_calendar.py`
  (`fetch_events`/`events_text`/`_line`), the tool's `source=local|outlook|all`
  (`calendar_tools.py:104-107,182-216`), and the Home merge
  (`workspace._outlook_calendar_state/_fetch/_row`, `workspace.py:4620-4647`,
  merged in `_calendar_html` at `:4849-4850`).
- **No Google Calendar code exists** — grep finds only this plan note and
  decision 0158's "future" line.

### 5.3 Design

- **Flag `FREEDA_GOOGLE_CALENDAR`**, default **off**, separate from
  `FREEDA_OFFICE_365`; owner-only; **no approval** (read-only, like Outlook reads
  and `system_tools`).
- **Read layer `google_calendar.py`** (new), mirroring `m365_calendar.py`:
  `fetch_events(start_iso, end_iso, limit)` → rows
  `{id, subject, start, end, all_day, location, meet}`, and
  `events_text(...)` → compact lines `subject · time · location · Meet`.
  Sources: `events().list(calendarId=..., timeMin, timeMax, singleEvents=True,
  orderBy='startTime')`; all-day uses `date`, timed uses `dateTime` (RFC3339 with
  offset) → local epochs.
- **Tool:** extend `_source()` / the `source` enum to add `google`; `all` = local
  + Outlook + Google. The `_agenda` merge gains a Google part (same one-source-
  must-not-blank-the-rest guard).
- **OAuth:** add `https://www.googleapis.com/auth/calendar.readonly` to the shared
  Google scope list and add a `build_calendar_service()` (or extract a
  `google_client.py` — see §5.7). Reuse `authorize()`.
- **Home widget:** a `_google_calendar_state/_fetch/_row` trio mirroring Outlook
  (kind `google`, its own chip), merged in `_calendar_html`, plus
  `WorkspaceApi.google_calendar_refresh()` and the 120 s cache.
- **Taint + owner:** Google content is external (taint) and calendars are private
  (owner-only), matching the Outlook path.

### 5.4 OAuth scope + re-consent (the key operational note)

Google tokens are **scope-bound**, and `gmail_client._scopes_ok()` treats a token
missing a needed scope as unusable. Adding `calendar.readonly` therefore makes
the **existing Gmail token insufficient** for the combined client until the owner
**re-consents**: `python gmail_client.py auth` (a browser consent). This is a
**live, owner-run step**; the tool's readiness check must surface it (the existing
`setup_hint()` already names the missing scope). Whether to share the Gmail token
or use a separate Calendar token is §5.7 q1.

### 5.5 Files to change

| File | Change |
| --- | --- |
| `gmail_client.py` | add `calendar.readonly` to `SCOPES`; add a calendar service builder (or extract a shared `google_client.py`) |
| `google_calendar.py` *(new)* | read layer over the Calendar v3 API |
| `calendar_tools.py` | `source` enum + `_agenda` merge gain `google` |
| `workspace.py`, `workspace_home.html` | Home widget: merge `google` rows + `google_calendar_refresh` |
| `docs/TOOLS.md`, a decision record, `docs/CHANGELOG.md` | when it ships |
| `tests/test_google_calendar.py` *(new)* | a scripted fake Google service |

No change to `agent.py`/`context.py` — the tool is still `calendar`.

### 5.6 Phases

- **G1** — `google_calendar.py` read layer + a scripted-fake test (no live call).
- **G2** — `source=google` in the tool + the Home widget merge; flag-off regression.
- **G3** — scope addition, decision record, `docs/TOOLS.md`, CHANGELOG.
- **G4** — **live**: owner re-consents, then one real read
  (`calendar action=today source=google`).

### 5.7 Open decisions (owner)

1. **Token:** add `calendar.readonly` to the Gmail token (one consent, re-auth) or
   a **separate** Calendar token/file?
2. **Writes:** read-only first (proposed), or also card-gated add/edit like Outlook?
3. **Scope of calendars:** primary only, or every calendar from `calendarList`
   (and a `calendars` action like Outlook's)?
4. **Recurrence:** expand instances (`singleEvents=True`, proposed) or show the
   series only?
5. **Meet:** detect `hangoutLink`/`conferenceData` and tag/Join (ties to CAL5)?

### 5.8 Risks and UNKNOWNs

- **Re-auth ripples:** changing the shared scope re-consents the token other
  Google work uses; coordinate it.
- **UNKNOWN (verify before building):** that the Google Cloud project has the
  **Calendar API enabled** and its OAuth consent screen includes the new scope
  (test users / app verification); whether the account is a consumer or Workspace
  account (affects app verification).
- **Timezone / all-day mapping** — the CAL §4 q2 question applies to Google too.
- **Quota:** Calendar API per-user rate limits; the widget cache (120 s) bounds
  reads.
- **Not a sync daemon** — reads are on demand, consistent with Outlook.

### 5.9 How to verify (planned)

```
python gmail_client.py status                     # shows the granted scopes
PYTHONPATH=. .venv/bin/python -c "import google_calendar"     # imports cleanly
PYTHONPATH=. .venv/bin/python -m pytest tests/test_google_calendar.py -q
```
Then with `FREEDA_GOOGLE_CALENDAR=1` after re-consent:
`calendar action=today source=google` returns today's events; the Home widget shows
the `google` rows (and nothing changes when the flag is off).

### 5.10 What this is not

Not a write-back to Google, not a background sync, not CalDAV (still CAL2's later
half), and not a change to the Gmail tool's own behavior beyond the added scope.

### 5.11 What shipped (2026-12-15, decision 0198)

Read-only, behind `FREEDA_GOOGLE_CALENDAR` (default off):

- **`google_calendar.py`** (new): `fetch_events(start_iso, end_iso, limit)` and
  `events_text(...)`, mirroring `m365_calendar.py`. Rows are
  `{id, subject, start, end, all_day, location, meet}`; reads the `primary`
  calendar with `singleEvents=True, orderBy='startTime'`; never raises.
- **Tool:** `source=google` reads Google in the `calendar` tool and `all` = local +
  Outlook + Google. Writes with `source=google` are refused (read-only).
- **Home widget:** `_google_calendar_state/_fetch/_row` (kind `google`, a rose
  chip, "Google Meet" in the detail) merged in `_calendar_html`, with
  `WorkspaceApi.google_calendar_refresh()`; the host's calendar refresh now calls
  both `outlook_calendar_refresh` and `google_calendar_refresh`.
- **Deviation from §5.3/§5.5 (OAuth):** instead of adding `calendar.readonly` to
  the shared `SCOPES` (which would make the existing Gmail token fail
  `_scopes_ok()` and break Gmail until re-consent), the code keeps `SCOPES` = Gmail
  and adds `CALENDAR_SCOPES` with its own readiness check (`calendar_configured`)
  and hint. `python gmail_client.py auth` now requests `ALL_SCOPES`, so one
  consent grants both. This keeps Gmail working on a Gmail-only token.
- **Live step (G4):** the Google Cloud project must have the **Calendar API
  enabled** and the consent screen must allow `calendar.readonly`; then run
  `python gmail_client.py auth` and set `FREEDA_GOOGLE_CALENDAR=1`.

Verified (2026-12-15): `tests/test_google_calendar.py` (**18**); full suite
**1,573 passed, 5 failed** (the same five pre-existing). Live read **UNKNOWN** —
not run, because it needs the owner's re-consent.