# 0203: AK5 2.x CLI invocation — `AK5_OUTPUT`, `/api/v1`, and the board command

- Date: 2026-12-16
- Status: accepted
- Source: the AK0 pre-check — AK5 installed (pipx, **2.0.3**) and running on
  `127.0.0.1:8787`; the owner asked to add an open task to AK5.

## Question

Does Freeda's `freeda_core.ak5` adapter invoke the installed AK5 2.0.3 CLI correctly?

## Finding

- AK5 2.0.3 has **no per-command `--json`**; structured output comes from the
  `AK5_OUTPUT=json` environment variable. `ak5 ticket list … --json` →
  `Error: No such option '--json'`.
- The CLI server address must include the **`/api/v1`** path. With
  `AK5_API_URL=http://127.0.0.1:8787` the CLI returns the dashboard's **HTML** error
  page; `…:8787/api/v1` (or the profile-only form) returns JSON.
- `ak5 board <id>` is a **text** view (`board view`), and it breaks under
  `AK5_OUTPUT=json` (HTML out). The structured board is `ak5 ticket list --board <id>`
  — a JSON **list**.
- A ticket's stage lives in `column_id` as `<board>_<stage>`, and the stage itself can
  contain `_` (`human_review`), so the stage is the column id **with the `<board>_`
  prefix stripped**, not the last `_` segment.
- AK5 was not installed on this machine. It cannot use port 8000 (Freeda's local model
  server holds it), so it runs on **8787**; `FREEDA_AK5_URL` points there.

## Consequence

- `freeda_core.ak5._call` now sets `AK5_OUTPUT=json` and a **normalised** `AK5_API_URL`
  (`_api_url()` appends `/api/v1` when the flag omits it); the `board` action is
  `ticket list --board <id>`; `board_counts` parses the `ticket list` JSON list and
  derives the stage with `_stage_of(row, board_id)`.
- `FREEDA_AK5_URL` may be given with or without `/api/v1`.
- Highest decision was 0202.
