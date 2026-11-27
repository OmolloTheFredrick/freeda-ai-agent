# 0079: The recent-updates base — sources behind one registry

- Date: 2026-11-27
- Status: accepted (R1 code ships behind `FREEDA_RECENT_UPDATES`, default off)
- Source: owner request — "create a recent updates base tool … later add abilities
  to retrieve and parse activity data from other sources"; owner confirmed the
  five open design questions the same day.
- Plan: `docs/RECENT_UPDATES_PLAN.md` (R1–R3).

## Question

How do we give Freeda one "what's new" surface across news, Jira, email, recent
work and banking without duplicating each existing client, and without one dead
source blanking the whole answer — and how does it stay inert until accepted?

## Finding

- Every source already has a client/data layer the existing tools sit on:
  `news_widget.fetch_feed`/`summarize` (`news_widget.py:398`, `:416`),
  `recent_work_widget.scan_recent` (`:112`), `jira_client.search_issues` (`:67`)
  with `jira_widget.sort_by_priority` (`:81`), `gmail_client.build_service`
  (`:236`), and `mpesa_store.query` (`:103`) / `mpesa_balances.latest` (`:157`).
- A tool is gated by two seams: it must be constructed in `agent.select_tools`
  **and** enrolled in the mode allowlist in `freeda_tools.json`; `select_tools`
  intersects the discovered tools with the mode list (`agent.py:279`). So it is
  enough to construct conditionally and enroll the name.
- `work` and `terminal` modes are `"*"` (allow all); only `chat` and `plan`
  needed the name added.
- There is no general preferences store: `~/.freeda/config.json` holds only
  `brains` and `codex_accounts`, and location is hardcoded in `freeda.py:96`
  (`LOCATION_NAME = "Nairobi"`, `LATITUDE`, `LONGITUDE`).
- The `notice` event already fans out to every surface (`mobile_bridge.py:260`,
  `live_turn.py:330`), so live updates can reuse it rather than add plumbing.

## Consequence

- New `recent_updates.py` (registry + `digest()` + `render()`) and
  `recent_updates_tool.py` (`action=digest/source/sources`), reusing the client
  layers above. `digest()` isolates a failing source as a result with an
  `error`; the rest still answer.
- New `preferences.py` over `freeda.preferences.json` in the project folder,
  seeded from `freeda.py`'s constants (Nairobi + the local/BBC feeds), so
  first-run behaviour is unchanged. The file is git-ignored as personal.
- `agent.select_tools` constructs the tool only when `FREEDA_RECENT_UPDATES` is
  on (`agent.py:205`); the name is enrolled in `chat` and `plan`
  (`freeda_tools.json:59`, `:122`).
- R1 is read-only and behind the flag. Live notices are R2 and more sources are
  R3 (`docs/RECENT_UPDATES_PLAN.md`).
