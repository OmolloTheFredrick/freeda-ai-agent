# 0187: Outlook mail is a second mailbox in the `email` tool (middle path)

- Date: 2026-12-11
- Status: accepted
- Source: owner asked to add Outlook to the email tool, then to build the
  "session/mail backend once and wire it into `email`" middle path

## Question

Add Microsoft 365 mail as a **separate** `office_365` tool (the shape of
`docs/OFFICE_365_TOOL_PLAN.md`), or as a second mailbox inside the existing
`email` tool — and how, so the M365 transport is built once.

## Finding

- The `email` tool is "one surface, two providers" (`email_tool.py`): `gmail`
  (interactive: search/read/thread/reply/draft/apply) and `brevo` (one-off send),
  routed by `email_providers.choose`. Interactive actions are forwarded to
  `GmailTool.execute`; every write goes through an approval card.
- `office-connect` 0.1.9 is installed (decision 0186). Its **MCP server did not
  start**: the pipx venv got `mcp` **2.3.0**, but office-connect uses the 1.x
  low-level API (`Server.list_tools()` / `Server.call_tool()`), which 2.x removed
  → `AttributeError: 'Server' object has no attribute 'list_tools'`. Pinning
  `mcp<2` (→ 1.30.0, the same version the repo `.venv` uses) fixes it.
- Real `tools/list` (46 tools) gives the schemas: `o365_search_mail`
  (structured `from`/`to`/`subject`/`since`/`query`/`limit`), `o365_get_mail`
  (`email_id`, `body_format`), `o365_get_mails` (`ids`), `o365_list_mail`,
  `o365_get_mail_categories`, `o365_get_profile`, `o365_unread_counts`. Message
  ids are Graph ids (`email_id`), and search is KQL/OData, **not** Gmail syntax.

## Consequence

Middle path built (slices 1–2, read-only):

- `mcp_stdio.py` — one generic stdio `MCPSession` (loop + `ClientSession`,
  reconnect-once, `run_blocking`, `flatten`), shared by any MCP-backed tool.
- `m365_session.py` — the M365 transport: `enabled()` (`FREEDA_OFFICE_365`),
  `available()` (keyfile + launcher, no network), `call`/`call_text`/`tools`,
  spawning `office-connect … --permission-level all` with a **clean env**.
- `m365_mail.py` — `OutlookMail`, read-only (`search`, `read`, `labels`,
  `profile`); writes and `thread` are refused with a clear message for now.
- `email_providers.availability()` gains `outlook`; `email_tool` gains
  `account: gmail|outlook` and routes interactive reads to the Outlook backend
  (`recipient` stays on Gmail, being a local lookup). Owner-only; flag default off.
- Later: write actions (reply/draft/send/apply) reuse the same session and the
  same approval card; a broader `office_365` tool (calendar/Teams/files) reuses
  `m365_session` for one shared subprocess.

Verified: `tests/test_m365_mail.py` (13) with a stubbed transport; one live
read-only smoke (`o365_check_connection`, `o365_unread_counts`, 46 tools); full
suite **1,494 passed, 5 failed** (the same five pre-existing). Highest decision
number was 0186, so this is 0187.
