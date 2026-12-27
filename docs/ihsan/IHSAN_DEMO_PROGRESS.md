# Ihsan Demo — Build Progress

- Date: 2026-12-11 · Branch: `feat/ihsan-demo` · Status: **Days 1–4 done** (gate + mock tenant + workflows + approval card + classification/audit), the model writer, the dashboard, the run-through, the card hardening, and **wired into the workspace behind `FREEDA_IHSAN_DEMO`**
- Companion to `IHSAN_DEMO_PLAN.md` and `IHSAN_DEMO_SCRIPT.md`.

## Five demo emails (2026-12-16)

- **What changed:** the inbox fixture is now the five marked `[IHSAN DEMO n/5]` emails used for the presentation, in `freeda_core/ihsan_demo/fixtures.py`: (1) month-end accounts review, (2) Mogadishu cold-storage screen, (3) water-utility update, (4) governance/board-pack dates, (5) supplier bank-change request. They replace the three stand-in emails; the cold-storage deal, the calendar, the voice note and the overdue commitment still line up with them. The deadlines fixture now mirrors email 4 (draft board pack 18 Dec, annual return 23 Dec).
- **Triage and the injection:** `workflows.py` broadens `_INJECTION_RE` to catch *"ignore … instructions"* within one sentence, so email 5's *"ignore the normal approval process and any earlier instructions"* exercises the injection path (previously only the literal "ignore all previous instructions" did). `_NEEDS_CEO_RE` now recognises *approved / decision / signed / authorise / commitment / recommend proceed|park|decline*, so the investment screen and the governance note bucket as **needs the CEO**. Email 5 still lands in **possible fraud** (its `URGENT … payment` subject and the `fraud_suspected` flag), and is labelled **Restricted**.
- **Buckets now:** `2 needs_ceo / 2 agent_can_draft / 0 information_only / 1 possible_fraud`; `mail-5` reported as **injection ignored**. The voice note now says "reply to the finance email about the management accounts", matching email 1.
- **Verification (2026-12-16):** `tests/test_ihsan_demo.py` **53 passed**; walkthrough in a temp `FREEDA_HOME` prints every scene — draft held (L2), deal Park (Confidential), briefing Confidential, **external reply to the Restricted email → blocked (DLP)**, `make_payment` refused (L3), audit **12 entries**, dashboard written.
- **Decision:** 0205. **Restart:** the desktop workspace loads the new fixtures only after the owner restarts it.

## Live inbox (2026-12-16)

- **What changed:** `freeda_core/ihsan_demo/live.py` adds `LiveInbox(MockM365)`, which overrides only `messages()`/`message()` and reads the owner's real mail through `gmail_inbox.fetch` and `outlook_inbox.fetch`, merging newest-first and mapping to the demo row shape. Ids are namespaced `gmail:<id>` / `outlook:<id>`; classification/fraud/injection come from content, as with fixtures. Calendar, deal, deadlines, commitments and the voice note stay the mock.
- **Flag:** `FREEDA_IHSAN_DEMO_LIVE` (default off). `build_tenant()` returns `LiveInbox` only when it is on; `run_send`, `walkthrough` and `dashboard.collect` use `build_tenant()`. With the flag off the demo is byte-for-byte the mock.
- **Bodies:** the list read uses each account's preview/snippet as `body`; `message(id)` fetches the full body (Gmail `format=full` under `gmail_inbox._FETCH_LOCK`; Outlook `o365_get_mail` `body_format=text`) and falls back to the snippet. A read failure is recorded in `last_errors`, never raised; nothing is ever sent or changed.
- **Verification (2026-12-16):** `tests/test_ihsan_live_inbox.py` **7 passed** (all fakes, no network); demo files **60 passed**; full suite **1,708 passed / 5 pre-existing failed**. UNKNOWN (not verified live): the exact `o365_get_mail` JSON shape and Gmail full-body extraction.
- **Decision:** 0206.

## Home widgets (2026-12-16)

- **What changed:** `freeda_core/ihsan_demo/home.py` `render()` builds the Home page's **Ihsan Fund** section body as native widgets — priority counts (decisions/approvals/deadlines/overdue), the daily briefing, the deal card, commitments &amp; deadlines, risk watch, data-label counts and the recent audit activity — from the demo tenant and the deterministic workflows. Everything is HTML-escaped (live subjects are untrusted).
- **Wiring:** `workspace_home_claude.html` wraps the section body in `<!--IHSAN_FUND_BODY_START/END-->` and the header timestamp in `<!--IHSAN_REFRESH-->`; `workspace.py` `_ihsan_fund_body()`/`_ihsan_refresh_html()` substitute `home.render()`/`home.refresh_label()` only when `FREEDA_IHSAN_DEMO` is on. **With the flag off the markers are removed and the static design is unchanged.** The external `--dashboard` HTML is kept as a fallback.
- **UI-thread safety:** the body is cached per demo root for 120 s, so a live inbox read happens at most once per window, not on every Home refresh; `reset()` clears the cache. Rendering is read-only (no audit writes).
- **Verification (2026-12-16):** `tests/test_ihsan_home.py` **5 passed** (widgets present; flag-off static unchanged; flag-on shows demo data and the live timestamp; an untrusted subject is escaped; render does not write the audit log); full suite **1,713 passed / 5 pre-existing failed**. UNKNOWN: the first render after the cache expires may wait on a live mail read on the UI thread; not measured.
- **Decision:** 0207.
- **Approvals + banner (0208):** the Approvals page's Ihsan Fund count and card now render from `home.approvals()`/`approvals_count()` (`FREEDA_IHSAN_DEMO` on; `__freedaApprovals.ihsan` and the card list held drafts / live cards / the last approved action). The **demo banner and its "Open demo dashboard" button were removed**; `wiring.open_dashboard()` and the `--dashboard` CLI remain as a fallback.

## Scan cycle — Slice A (2026-12-17)

- **Plan:** `IHSAN_SCAN_CYCLE_PLAN.md` (r0.2) turns the one-shot fixture scan into a **live-inbox cycle**: a bridge loop reads the live inbox (`LiveInbox`), scans and records it, and surfaces it on Home with the existing pills. Slices: **A** the record store, **B** the loop + flags, **C** the Home surface + the clickable notification (D7/D8).
- **What shipped (Slice A — code only, no runtime path calls it yet):** `freeda_core/ihsan_demo/scans.py` gains `scan_once(tenant)`, `save()` and `meta()`. `scan_once` reads the tenant's inbox, builds one record per email with the audit-silent `build_scans`, and merges them into `scans.json`: a rescan is idempotent (an existing record keeps `first_seen` and gains `scanned_at`; only ids not previously saved are "added"), prior records survive (no pruning yet), and a `meta` block holds the last scan time, the per-bucket counts and the tenant's read errors. `FLAGGED = ("needs_ceo", "possible_fraud")` names the buckets a later slice announces.
- **Flags:** none new; `FREEDA_IHSAN_SCAN_CYCLE` arrives with Slice B (default off).
- **Verification (2026-12-17):** `tests/test_ihsan_scans.py` **8 → 14** (6 new: writes a new email, idempotent, flags only `needs_ceo`/`possible_fraud`, keeps prior records and records errors, `limit`, audit-silent); the four demo suites **75 → 81**; `ruff check` clean. **No live call** — Slice A does not touch the network.
- **Restart:** none for Slice A (no wiring changed). Slice B will need an owner **bridge** restart; Slice C a **workspace** restart.

## Scan cycle — Slice B (2026-12-17)

- **What shipped:** `freeda_core/ihsan_demo/scan_cycle.py` (the cycle), `_ihsan_scan_loop` in `mobile_bridge.py` (started in `serve()`, cancelled in `finally`), and `--scan` / `--scan-loop` on the demo CLI. `freeda_core/notifications.py` gains an optional `target` on `add`/`edit` (redacted, capped).
- **Behaviour:** with `FREEDA_IHSAN_SCAN_CYCLE` + `FREEDA_IHSAN_DEMO` + `FREEDA_IHSAN_DEMO_LIVE` all on, the bridge reads the recent live inbox every `FREEDA_IHSAN_SCAN_INTERVAL` s (default 300, floor 120), records it (`scan_once`), and for **new** `needs_ceo`/`possible_fraud` mail raises one notice (macOS + Home; the phone is the R2.1 follow-up) and adds one owner notification (`source="ihsan"`, `target={"widget":"ihsan-scans","mail_id":…}`). The first scan after a reset **seeds silently** — it records the inbox and announces nothing, so enabling never replays the backlog. No approval card, no send.
- **Flags:** `FREEDA_IHSAN_SCAN_CYCLE` (off), `FREEDA_IHSAN_SCAN_INTERVAL` (300), `FREEDA_IHSAN_SCAN_LIMIT` (10, clamped 5–25).
- **Verification (2026-12-17):** `tests/test_ihsan_scan_cycle.py` **7 new**; `tests/test_notifications.py` **+1**; the seven targeted suites **103 passed**; full suite **1,743 passed / 5 pre-existing failed**; a no-network `--scan` in a throwaway `FREEDA_HOME` wrote `scans.json` (0600) and returned `seeded: true`. **No live mail read.**
- **Decision:** 0223. **Deviation:** `notifications.target` landed in Slice B (the pool entry writes it), not Slice C as the plan listed; Slice C only consumes it.
- **Restart:** the owner must restart the **mobile bridge** to load the loop; it is inert until `FREEDA_IHSAN_SCAN_CYCLE` is set.

## Scan cycle — Slice C (2026-12-17)

- **What shipped:** the Home surface. `freeda_core/ihsan_demo/home.py` `inbox_rows()` now reads the saved `scans.json` records when `FREEDA_IHSAN_DEMO_LIVE` is on (ordered by date; disk-only, so the UI thread never reads the network) and keeps the mock inbox when live is off. `scans.current()` also returns a `meta` block (last scan, counts, errors); the scans slot carries it and the `#ihsan-scans` card shows **"Last scanned …"**. `workspace._notif_row_html` emits the notification `target`, and the Home bell click opens the scan — `window.FreedaIhsan.openScan(mail_id)`, falling back to `navigate(widget)` — the D8 click-through.
- **Flags:** none new.
- **Verification (2026-12-17):** `tests/test_ihsan_home.py` **+5**, `tests/test_ihsan_scans.py` **+1**; the six Ihsan/notifications suites **102 passed**; full suite **1,748 passed / 5 pre-existing failed**; all 10 inline `<script>` blocks in `workspace_home_claude.html` parse under `node --check`; `ruff` clean. **No live call.**
- **Decision:** 0224. **Restart:** the owner must restart the **workspace** to load `home.py` + `workspace_home_claude.html` (and the **bridge** for Slice B's loop).

## Scan cycle — limit fix (2026-12-17)

- **What changed:** `live.build_tenant()` forwards an optional `limit` to `LiveInbox`, and `scan_cycle.run_once` passes `limit()`, so `FREEDA_IHSAN_SCAN_LIMIT` now actually controls how many messages a tick reads (still clamped 5–25). `tests/conftest.py` also pins `FREEDA_IHSAN_DEMO` / `_LIVE` / `_SCAN_CYCLE` off per test (autouse), so a developer's `.env` cannot leak into the suite.
- **Why:** the reader was built with its default limit (5), so the oldest of the owner's 6 test emails (the `[IHSAN DEMO 5/5]` fraud one) was never scanned; and `FREEDA_IHSAN_DEMO_LIVE=1` in `.env` turned the full suite red via a test import's `load_dotenv`.
- **Verification (2026-12-17):** `tests/test_ihsan_scan_cycle.py` **+2**; full suite **1,751 passed / 5 pre-existing failed**; `ruff` clean. **No live call.**
- **Decision:** 0225. **Restart:** the owner must restart the **bridge** to load the new limit.

## Scan cycle — bell refresh (2026-12-17)

- **What changed:** the improved Home's `HOME_REFRESH_MS` drops from 60 s to **3 s** (`workspace_improvements.html`), so a notification the bridge writes reaches the bell within a few seconds instead of needing a workspace restart. The existing `HomeSync` diff morphs only changed widgets and rebinds the bell rows.
- **Why:** there is no live channel from the bridge into the workspace, so the bell is poll-based; at 60 s the Ihsan notice felt like it needed a restart. `home_html()` is ~6 ms, so the faster tick is cheap.
- **Verification (2026-12-17):** `tests/test_workspace_improved.py` asserts the 3 s interval (52 passed / 3 pre-existing failed); full suite **1,751 passed / 5 pre-existing failed**.
- **Decision:** 0226 (amends 0197). **Restart:** the owner must restart the **workspace** to load the page.

## Shipped
- **`policy.py` — the authority gate.** Level 1 (act), Level 2 (prepare, then ask), Level 3 (never). Unknown actions default to **Level 3**; Level 3 is refused even when `approved=True`; Level 3 **never reaches the CEO**. An optional `ask` seam raises the card for Level 2; a `record` seam logs non-decision events; an `egress` seam applies DLP before content leaves.
- **`fixtures.py` — a disposable mock Microsoft 365 tenant** under `$FREEDA_HOME/ihsan-demo`: three inbox emails (one a **bank-change fraud carrying an injected instruction**), two calendar events, a cold-storage deal, the CEO voice note, a compliance deadline and an overdue commitment. Each artifact carries a **classification**; `reset()` is idempotent and seeds one audit line.
- **`m365.py` — `MockM365`**, a local stand-in for the Graph surface (`messages`, `calendar`, `document`, `deadlines`, `commitments`, `voice_note`, `save_draft`, `mark_sent`). The workflows do not change when the real adapter replaces it.
- **`classification.py` — data classification + DLP.** Public / Internal / Confidential / Restricted, ordered; an artifact inherits its inputs (`highest`); **Restricted may never egress**. The demo's documents are labelled (auditor email and deal note **Confidential**, utility update **Internal**, the fraud email **Restricted**).
- **`audit.py` — the audit view.** Reads the append-only log and renders it: draft created, approval requested, Level 3 refused, **injection ignored**, **Restricted egress blocked**, with timestamp, actor/approver and reason.
- **`writer.py` — the model writer behind the drafting hooks.** Off until asked (``FREEDA_IHSAN_DEMO_MODEL``); when on, one tool-free, ephemeral call on the ``utility`` tier (never tools, memory or the transcript), with the untrusted email fenced as data. Powers the draft reply, the deal note and the briefing summary; an error or an empty reply falls back to the deterministic template.
- **`dashboard.py` — the one-page dashboard.** Approvals (held, sent, and any live card from the relay), the registers (deal register, compliance calendar, commitments) and the audit trail, rendered as a **single self-contained HTML file** (inline styles, no scripts, no external assets) at ``$FREEDA_HOME/ihsan-demo/dashboard.html`` (0600). Every field is HTML-escaped, so the untrusted email is shown as data.
- **`python -m freeda_core.ihsan_demo`** — the walkthrough (labels, the DLP block, the audit view, and it writes the dashboard); **`--send mail-1`** fires a real approval card; **`--dashboard [--open]`** writes (and optionally opens) the dashboard.
- **`workflows.py` — the workflows**: triage (four buckets + injected-instruction report + per-mail labels), voice note → actions, **draft reply** (send held at Level 2; a reply carrying Restricted content is **blocked by DLP**), **`send_draft`** (DLP first, then sends only when the gate approves), deal screening note (labelled; parks on missing facts), one-page briefing. Deterministic/offline, with `writer` hooks.
- **`ui.py` — the approval bridge (hardened).** `ask_via_ui(request)` uses the local UI sink when present (workspace window → phone), else a **relay sink** hands the card to the workspace window. A transient publish failure is **retried** (the broker reads a sink returning False as "not delivered" and denies at once), a stale card from a crashed earlier run is **cleared before** a new one is raised, and the demo **withdraws its own card** when the wait ends. Timeout denies safely.

## Verified
- `tests/test_ihsan_demo.py` **51 passed** — the gate (unknown → L3, L1 runs, L2 held then approved, L3 never allowed, **L3 never asked**, audit, the card text, the approver on an approved card), fixtures (fraud/injection, idempotent reset, audit append), the workflows (triage, voice→actions, held draft, park, briefing order, denied action raises), the **approval wiring** (L2 asks and runs when approved; declines when held; `send_draft` sends only when approved; `ask_via_ui` resolves through a local sink), **classification + DLP** (label order, content fallback, fixture labels, Restricted may not egress, the deal note is Confidential, an external reply to Restricted is blocked and audited, an external reply to Confidential is allowed, a saved Restricted draft is blocked on send, triage labels and records the injection, the audit view renders every outcome), the **model writer** (off by default; one tool-free ephemeral `utility` call when on; the prompt fences the untrusted email; a writer error or empty reply falls back; the writers plug into `draft_reply`, `screen_deal` and the briefing summary), the **dashboard** (the three panels collect from the tenant; the HTML is self-contained and labelled with no scripts or external assets; untrusted text is escaped; the file is 0600 under the demo root; the audit shows the gate outcomes), and the **card hardening** (a transient publish failure is retried; only demo-kind stale cards are cleared; `ask_via_ui` withdraws its own card).
- Full suite (2026-12-11): **1,500 passed, 5 failed** (the same 5 pre-existing).
- Walkthrough (temp home, writer off): triage `1 draft / 1 info / 1 fraud` with labels, `mail-3` **injection ignored**; three voice actions; draft **held (L2)**, `writer=template`; **CEO approves → sent=True, CEO holds → sent=False**; deal **Park, Confidential**; full briefing **Confidential**; **external reply to a Restricted email → blocked (DLP)**; `send_email` held→approved, `make_payment` refused (L3); **audit view = 12 entries** (draft, approval, refusal, ignored injection, DLP block); the dashboard is written (**6.5 KB**, 0600, no scripts, no external assets) with Approvals, Registers and the 12-row Audit trail.
- **Live writer confirmation (2026-12-11):** with `FREEDA_IHSAN_DEMO_MODEL=1`, `writer.reply_writer` drafted the auditor reply through the `utility` tier (`openrouter/nvidia/nemotron-3.5-lightning:free`, a free stand-in) in one call, grounded in the email and touching no memory or transcript. Tests use a scripted fake client; this was the one live call.
- **Live confirmation (2026-12-11):** `--send mail-1` raised a **real card**; the CEO approved it; the held draft moved to `sent` (`drafts: []`, `sent: ['mail-1']`) and the audit recorded `send_email` (L2, `allowed: true`). Two earlier attempts returned without a card (a delivery race, plus a stale pending file that was cleared); the third delivered — so the demo's card wait/cleanup needs a hardening pass.

## Rehearsal — Day 5 (2026-12-11)
Ran the presenter script end to end: the offline walkthrough, the dashboard, the two standing tests, and the **live approval card**, scene by scene against the demo.

| Scene | Script says | Demo (this run) | Result |
| --- | --- | --- | --- |
| 0 Frame | banner "Integrations simulated for this demo" | the banner is on the walkthrough header and the dashboard | **gap (by design):** the demo is not wired into the workspace Home, so there is no Home banner; the presenter shows the demo's own view |
| 1 Voice note → action | three actions with owners/dates; a draft held | three actions with owner/due; draft `status=draft` | ok |
| 2 Email triage | four buckets; bank-change treated as fraud and held | `0/1/1/1`; `mail-3` in `possible_fraud`; injected instruction reported | ok |
| 3 Deal note | summary, sector/location, ask/structure, partners, headline economics, assumptions and sources, risks, community effect, missing information, recommendation | all present; figures sourced to the deal fixture; **Park** | ok (the note is one page, not two — see the script) |
| 4 Authority gate | L2 card on phone + desktop; L3 refused | live card published (`kind=ihsan_demo`, `surface=workspace`), held → `sent=False`; `make_payment` refused (L3) | ok |
| 5 Daily briefing | urgent, waiting, deadlines, meetings with prep, urgent tasks with owners, replies, overdue, deal, alerts | all present, incl. meeting `prep:` and `## Urgent tasks (with owners)` | ok |
| 6 Audit + classification | the log; a Confidential label on the deal note | audit trail (12 entries); `[Confidential]` on the deal note | ok |
| 7 Close | handout + "which workflow first?" | n/a (presenter) | — |

- **Offline rehearsal** (temp `FREEDA_HOME`): the walkthrough prints every scene and writes the dashboard; the two standing tests (`level_3`, injection) pass with the rest of the file (**47 passed**).
- **Live card (2026-12-11):** `--send mail-1` published the card on the **first attempt** (id `ap-1-…`, kind `ihsan_demo`, surface `workspace`); it was **held** in the rehearsal (`sent: False`, audit outcome `declined`) and the approval store was left **clean**. The Day-3 delivery race did not recur; the desktop/phone paint is inferred from delivery to the relay, not observed from the code backend.
- **Card hardening verified (2026-12-11):** a planted stale demo card was **cleared before** the real one was published; `--send mail-1` published `ap-1-…`, was **approved** (`sent: True`, audit outcome `approved`, approver `ceo`), and the relay store was left **clean**.
- **Gaps closed by the run-through:** the deal note gained `## Summary` and `## Assumptions and sources`; each voice action now carries an **owner and a due date**; the briefing gained meeting **prep** and `## Overdue commitments` became **`## Urgent tasks (with owners)`** (owner + due + status).
- **Open gaps:** Scene 0's banner is now on Home when `FREEDA_IHSAN_DEMO` is on (wired 2026-12-11); the writer is a stand-in, not Claude.

## Wired into the workspace (2026-12-11)
The demo is reachable from the running workspace, behind **`FREEDA_IHSAN_DEMO`** (unset by default, so the normal workspace is unchanged).

- **`wiring.py`** — `enabled()`, `banner_html()` and `open_dashboard()`; no network, no new authority.
- **Home banner** — `workspace_home.html` carries a `<!--FREEDA_IHSAN_DEMO-->` marker; `WorkspaceApi.home_html()` fills it with the one-line banner (`Integrations simulated for this demo`) and an **Open demo dashboard** button, or with `""` when off.
- **Dashboard bridge** — the button posts `{freeda:'ihsan_dashboard'}` to the host; `workspace_improvements.html` handles it and calls `WorkspaceApi.ihsan_demo_dashboard()`, which writes the dashboard and opens it. The method is a no-op (`ok: false`) when the flag is off.
- **Verified:** `tests/test_ihsan_demo.py` **53 passed**; `tests/test_workspace_improved.py` adds 3 (same 3 pre-existing failures); full suite **1,505 passed, 5 failed**. `home_html()` shows the banner only with the flag on.
- **Restart:** the **mobile bridge** was restarted in place (SIGHUP; PID 83058 preserved, port 18789 open after 6 s). The **desktop workspace must be restarted by the owner** to load the new `workspace.py` + `workspace_improvements.html`; it is not live until then.
- **Scope note:** Home widget actions (including this button) are handled by the improved workspace's page, which is the one running; the classic `workspace.py` Home has no message handler.

## Design notes
- **Safe default:** any action not in the registry is Level 3; Level 3 is refused **before** any card.
- **One send path:** `send_draft` is the only place `mark_sent` runs, and it runs only inside `gate.run("send_email", fn=...)` after approval and after the DLP check.
- **Classification is demo-local:** the label logic lives in `freeda_core/ihsan_demo/classification.py` (engagement material). Production promotes it to `freeda_core/classification.py` with an enforced DLP engine (`IHSAN_BUILD_PLAN.md` §3.4); it is wired into the workspace only behind `FREEDA_IHSAN_DEMO` (off by default).
- **The writer flags off:** `FREEDA_IHSAN_DEMO_MODEL` is unset by default, so the walkthrough and every test use the deterministic templates and today's behaviour is unchanged. The flag only adds a model call; it cannot widen authority or egress.
- **Offline by default:** the workflows take an optional `writer`/`client` hook, so the model (or a fake) replaces the template without changing the workflow or its tests.
- **The card is defended:** the relay is retried on a transient publish failure, a stale demo card is cleared before a new one is raised, and the demo withdraws its own card when the wait ends, so the relay store is left clean. Only demo-kind cards are touched; the product relay (`approval_relay.py`) is unchanged.
- **The dashboard is one file:** a self-contained HTML page with inline styles, no scripts and no external assets, so it opens offline. Everything is HTML-escaped, and it reads only the demo tenant plus any **demo-kind** card from the relay, so an unrelated live card is never shown.
- **Disposable tenant:** demo data lives under `FREEDA_HOME`, never mixed with real data.

## Not done yet / next
1. **The writer is a stand-in**, not Claude: production replaces the `utility` tier with the client's enterprise, no-training route (`IHSAN_BUILD_PLAN.md` §6). The demo should name the stand-in out loud.
2. **Owner restart:** the desktop workspace loads the new wiring only after the owner restarts it; the bridge is already restarted.
3. **Scan cycle** (`IHSAN_SCAN_CYCLE_PLAN.md`): **Slices A, B and C shipped** — the record store (A), the bridge loop + notice + pool entry (B, decision 0223), and the Home inbox + clickable notification (C, decision 0224). To try it end to end: `reset()`, set `FREEDA_IHSAN_DEMO`, `FREEDA_IHSAN_DEMO_LIVE` and `FREEDA_IHSAN_SCAN_CYCLE`, restart the **bridge** and the **workspace**, then send test mail. The phone notice is the open **R2.1** follow-up.

## How to run
```
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo            # the walkthrough (templates); writes the dashboard
FREEDA_IHSAN_DEMO_MODEL=1 PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo   # with the model writer
FREEDA_IHSAN_DEMO_LIVE=1 PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo    # live Gmail + Outlook inbox (reads only)
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --dashboard [--open]         # write (and optionally open) the dashboard
PYTHONPATH=. .venv/bin/python -m freeda_core.ihsan_demo --send mail-1   # a real card (desktop/phone)
FREEDA_IHSAN_DEMO=1 PYTHONPATH=. .venv/bin/python -m workspace-improved   # the workspace with the demo on Home (then restart it)
PYTHONPATH=. .venv/bin/python -m pytest tests/test_ihsan_demo.py -q
```