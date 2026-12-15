# 0198: Google Calendar (CAL2) — read-only into the calendar tool and Home widget

- Date: 2026-12-15
- Status: accepted
- Source: owner asked to add Google Calendar events to the `calendar` tool and the
  Home Calendar & Meetings widget; scope §5 of `docs/CALENDAR_PLAN.md`

## Question

How do Google Calendar events reach the `calendar` tool and the Home Calendar &
Meetings widget — and how is the OAuth scope handled without breaking Gmail?

## Finding

- Google OAuth is already wired for Gmail (`gmail_client`), but `SCOPES` is
  `gmail.modify` only, and `_scopes_ok()` treats a token missing a needed scope as
  unusable. Adding `calendar.readonly` to the shared `SCOPES` would make the
  **existing Gmail token fail** and break Gmail until the owner re-consents.
- The Outlook path (`m365_calendar.py`, `calendar_tools._source=outlook`, and
  `workspace._outlook_calendar_*`) is the template to mirror.
- Calendar v3 returns `dateTime` (RFC3339) for timed events and `date` for all-day;
  `hangoutLink`/`conferenceData` mark a Google Meet link; recurrences expand with
  `singleEvents=True`.

## Consequence

- New **`google_calendar.py`** read layer: `fetch_events` / `events_text`, rows
  `{id, subject, start, end, all_day, location, meet}`, `primary` calendar,
  `singleEvents=True`, never raises.
- **`gmail_client`**: `SCOPES` stays Gmail; add `CALENDAR_SCOPES` / `ALL_SCOPES`,
  `calendar_scopes_ok`, `calendar_configured`, `calendar_setup_hint`, and
  `build_calendar_service()`. `authorize(scopes=...)` selects what a token must
  cover; `python gmail_client.py auth` requests `ALL_SCOPES`, so one consent grants
  both and a Gmail-only token keeps working.
- **`calendar_tools`**: `source=google` (and `all` = local + Outlook + Google);
  Google **writes are refused** (read-only).
- **`workspace`**: `_google_calendar_state/_fetch/_row` (kind `google`, rose chip,
  "Google Meet" in the detail) merged in `_calendar_html`;
  `WorkspaceApi.google_calendar_refresh()`; the host's calendar refresh calls both
  the Outlook and Google refreshers. Behind `FREEDA_GOOGLE_CALENDAR` (default off).
- **Live step (G4):** the Google Cloud project must have the Calendar API enabled
  and the consent screen must allow `calendar.readonly`; then
  `python gmail_client.py auth` and `FREEDA_GOOGLE_CALENDAR=1`.

Verified: `tests/test_google_calendar.py` (**18**); full suite **1,573 passed, 5
failed** (the same five pre-existing). Live read is **UNKNOWN** — not run, because
it needs the owner's re-consent. Highest decision was 0197.