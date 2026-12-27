# 0222: Ihsan scan records — the emitter

- Date: 2026-12-17
- Status: confirmed
- Source: the owner asked to implement the scan-record emitter (steps 1–4) on a
  branch off `feat/ihsan-demo`.

## Question

How does the Home "Ihsan" integration get one scan record per email (verdict,
brief, checks, links, status), and how is it emitted without breaking the page?

## Finding

- No per-email scan record existed. `workflows.triage()` yields
  `{buckets, labels, injections, counts}` — a bucket and a data label, not checks
  or a brief.
- The Home page already emits JSON by string-replace with `<` escaped:
  `<!--FREEDA_BRIEF_JSON-->` and `<!--FREEDA_APPROVALS_JSON-->` use
  `json.dumps(...).replace("<", "\\u003c")` in `workspace.py::home_html()`.
- The demo inbox rows (`#inbox-reply-demo`) were three static rows with no ids, so
  a scan pill could never attach to them.

## Consequence

- **`freeda_core/ihsan_demo/scans.py`** — `build_scans(messages, deals)` builds one
  record per email: `bucket`, `label`, `injection`, `brief`, `checks`
  (`pass|warn|fail` from the fraud flag, the injection flag and the DLP
  `may_egress`), `links` (demo mail→deal/commitment map), `body`, `status`,
  `progress`; plus the deal register rows. It uses an **audit-silent gate**, so
  building records never appends to `audit.jsonl`. `current()` reads the saved set.
- **`fixtures.reset()`** writes `scans.json` (0600) once, so the record is recorded.
- **`workspace.py`** — new `<!--IHSAN_SCANS_START/END-->` slot filled with
  `json.dumps(...).replace("<", "\\u003c")` when the demo is on, and
  `<!--IHSAN_INBOX_START/END-->` swaps the static demo inbox for
  `home.inbox_rows()` (each row carries `data-mail-id="mail-N"`).
- **`workspace_home_claude.html`** — the `ihsanScansData` JSON slot and the inbox
  markers.
- Flags: `FREEDA_IHSAN_DEMO` unchanged (off by default); with it off the markers are
  removed and the static page is unchanged.
- Tests: `tests/test_ihsan_scans.py` (8); the existing Ihsan tests still pass (60).

Highest decision was 0213; **0222** avoids collision with the in-flight branches
that hold 0214–0221.