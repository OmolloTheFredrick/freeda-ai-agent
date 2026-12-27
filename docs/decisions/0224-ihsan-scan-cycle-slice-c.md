# 0224: Ihsan scan cycle — Slice C (the Home inbox, the clickable notification)

- Date: 2026-12-17
- Status: accepted
- Source: `docs/ihsan/IHSAN_SCAN_CYCLE_PLAN.md` Slice C

## Question
How does a scanned email reach the Home inbox, and how does clicking a Home notification
open the scan it is about?

## Finding
- **The inbox keyed off the fixtures.** `home.inbox_rows()` built the demo rows from
  `fixtures.load("inbox")`, so with live mail the scan-pill ids (`gmail:` / `outlook:`)
  never matched a row and no pill attached. It now reads the saved `scans.json` records
  when `FREEDA_IHSAN_DEMO_LIVE` is on — **disk-only**, never a network read, because
  `inbox_rows` runs on the UI thread inside `home_html` (the same reason `home.render()`
  is cached 120 s). With live off it keeps the mock inbox, so the offline demo and the
  flag-off page are unchanged.
- **The scan metadata is now shown.** `scans.current()` gained a `meta` block (last scan
  time, per-bucket counts, read errors); the scans JSON slot carries it and the
  `#ihsan-scans` card renders a "Last scanned …" line.
- **Notifications carried no link.** `notifications.add`/`edit` accept an optional
  `target` (decision 0223). `workspace._notif_row_html` now emits
  `data-notif-target-widget` / `data-notif-target-mail`, and the Home bell's click handler
  routes a targeted row: `window.FreedaIhsan.openScan(mail_id)` opens the scan modal,
  falling back to `navigate(widget)`; a click always marks the notification read.
- **The target is reachable.** `#ihsan-scans` is inserted as a sibling of `#ihsan-fund`
  (`renderScansCard`), so navigating to it works even while the Ihsan section is collapsed.

## Consequence
- Live scanned mail appears in the Home inbox with matching pills; a flagged scan's
  notification in the bell opens that scan on click.
- No new flag. The flag-off Home is unchanged (`test_home_html_off_keeps_the_static_design`
  and the two off-region tests hold).
- Final slice: the owner restarts the **workspace** to load `home.py` and
  `workspace_home_claude.html`; the **bridge** restart from Slice B still applies for the loop.