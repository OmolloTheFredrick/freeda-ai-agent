# Recent updates — plan (R1–R3)

A single "what's new" surface for Freeda: one read-only digest across news,
Jira, email, recent work and banking, plus live notices when something lands.
The owner asked for it on 2026-11-27 and answered the open design questions the
same day (see "Owner decisions").

Authority: the code wins on facts. Verify line numbers before quoting them; they
drift. Where this plan and `AGENTS.md` disagree on a working rule, `AGENTS.md`
wins.

## 1. Shape

Two new modules and one tool, plus a preferences file:

| Piece | File | Role |
| --- | --- | --- |
| Base | `recent_updates.py` | Source registry + `digest()` + `render()` |
| Tool | `recent_updates_tool.py` | `BaseTool` adapter (`action=digest/source/sources`) |
| Preferences | `preferences.py` | `freeda.preferences.json` accessor |

A **source** is any object with `name`, `available()` and
`fetch(spec) -> SourceResult`. `digest()` walks the registered sources and
isolates failures: one down feed or expired token yields a `SourceResult` with an
`error`, never an exception that blanks the rest (`recent_updates.py:385`).

The base reuses the *client/data* layers the existing tools already sit on, not
the tools themselves: `news_widget.fetch_feed`/`summarize`,
`recent_work_widget.scan_recent`, `jira_client` + `jira_widget`,
`gmail_client`, and `mpesa_store`/`mpesa_balances`. It never imports `webview`
at module scope, so it is safe headless (the bridge imports `agent`).

The built-in sources map to what already exists:

| Source | Reuses | Answers |
| --- | --- | --- |
| `news` | `news_widget.py` feeds (`:51`, `:62`, `:73`) + `summarize` (`:416`) | latest news near the user / on their topics |
| `jira` | `jira_client.search_issues` (`:67`), `jira_widget.sort_by_priority` (`:81`) | open, prioritized, most recently updated tickets |
| `email` | `gmail_client.build_service` (`:236`) | unread inbox mail that needs action |
| `work` | `recent_work_widget.scan_recent` (`:112`) | files worked on lately |
| `banking` | `mpesa_store.query` (`:103`), `mpesa_balances.latest` (`:157`) | recent M-PESA activity + balances |

## 2. Owner decisions (2026-11-27)

1. Preferences live in a dedicated `freeda.preferences.json` in the project
   folder (git-ignored, since it is personal).
2. The email "needs action" rule stays a heuristic for now: unread, in the
   inbox, not promotions or social, recent (`recent_updates.py:42`).
3. Jira priority reuses the widget's order (`PRIORITY_RANK`, then updated DESC);
   refine later.
4. Live scope: **all** notices, not banking only.
5. News keeps the local one-line summaries for now (costs a little `utility`
   quota); changeable later.

## 3. Phases

### R1 — the base (this phase)

Registry + the five adapters + `preferences.py` + the tool, all behind
`FREEDA_RECENT_UPDATES` (default off). Unit tests use scripted fakes for every
client; no live calls, no network. See
`docs/decisions/0079-recent-updates-base.md`.

Flag behaviour: with the flag off, `agent.select_tools` never constructs the
tool (`agent.py:205`), so no mode can offer it. `agent.py:33` imports the base
module, which only builds source objects — no I/O.

### R2 — live notices (shipped, behind the flag)

`recent_notices.py` reads the digest, remembers what it announced in
`~/.freeda/recent_notices.json`, and banners only genuinely new items. Banking
is event-driven from the M-PESA gateway; mail and Jira are polled by the
bridge's `_notices_loop`. The first poll seeds silently. Delivery is injected:
`push_event` for phones and a macOS banner for the desktop. Notices carry a
short label and derived fields, never the body. See
`docs/decisions/0080-live-notices.md`.

**Named gap:** the phone app drops `notice` frames outside a turn, so the banner
is desktop-only today; showing it on the phone is R2.1.

**Forwarded SMS (decision 0081):** the same loop syncs
`mpesa_messages` (read-only on `chat.db`, idempotent) and banners the
references it accepts, so iPhone-forwarded M-PESA SMS notice too. A row older
than `max(1 h, 4 × interval)` is remembered but kept quiet, so a first sync or
a wake-from-sleep does not replay history.

**Prerequisite (decision 0082):** the app that hosts the bridge needs Full Disk
Access to read `chat.db`. Grant it to Freeda Terminal and relaunch that app; a
bridge-only restart keeps the old decision. Without it the reader reports "not
readable" and stays silent, which is by design.

**Banner identity (decision 0083):** `desktop_notify` runs `notify_helper.py`
under a Freeda bundle's interpreter, so the banner shows Freeda's name and icon
rather than "Script Editor" and its pencil; `osascript` stays as the fallback.
The bundle order is Freeda's call (decisions 0084, 0085): `Freeda.app` (main)
and `Freeda Mini.app` carry the portrait and come first, with the Terminal and
Workspace bundles as fallbacks that show their own icons. All four Freeda
surfaces are covered, and both portrait bundles share the `ai.freeda.mini`
identity.

### R3 — more sources (planned)

Calendar, tasks, Telegram and others drop into the same registry via
`register(source)`; nothing else changes.

## 4. Invariants

- **Flag off by default.** R1 ships inert; the default flips only after
  acceptance, in its own commit, and the flag stays.
- **Read-only.** The tool never writes Jira, sends mail, or moves money. Mailbox
  changes stay behind `gmail_tool`'s approval card.
- **Taint.** News bodies, email text and SMS are external, untrusted data. The
  tool returns them as data; a turn that consumes them should be marked tainted
  so memory writes queue as proposals. The taint gate exists
  (`freeda_core/policy.py:122`); the wiring is the Phase-4
  `memory_file_tools.set_tainted` stub — a dependency to name, not assume done.
- **Privacy.** No raw email/SMS/prompt text into audit rows, journals, notices
  or `meta`: counts and ids only. `freeda.preferences.json` is git-ignored.

## 5. Verification

- Suite: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- New tests: `tests/test_recent_updates.py`, `tests/test_preferences.py`,
  `tests/test_recent_notices.py` (R2, including an aiohttp gateway test).
- Flag-off regression: `test_agent_hides_the_tool_when_the_flag_is_off`.
- R2 live banner is UNKNOWN without a real SMS or a live inbox; the gateway and
  detection paths are covered by fakes.
