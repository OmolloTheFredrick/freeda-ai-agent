# 0192: Outlook bulk send in the `email` tool

- Date: 2026-12-14
- Status: accepted
- Source: owner asked to continue integrating Outlook into the `email` tool

## Question

The `email` tool advertised `action=send_bulk`, but `account=outlook` refused it
("Outlook bulk send is not available yet"). What Outlook gap actually remained in
the `email` tool, and how should bulk send work?

## Finding

- Outlook reads (search/read/labels/profile) and writes (send/draft/reply/apply)
  already shipped (decisions 0187–0189) and are live.
- `thread` and `star`/`unstar` are genuinely unsupported: office-connect exposes
  no conversation endpoint and no flag tool (decision 0188).
- The **one** advertised action still refused was `send_bulk` — the
  `account=outlook` branch of `email_tool._send_bulk` returned "not available yet".
  office-connect has `o365_send_mail {to[], subject, body}`; a bulk send is one
  call per message, so it is buildable behind the usual card.

## Consequence

- `email_tool._send_bulk` parses items first, then routes `account=outlook` to the
  Outlook backend (same empty/cap checks as the Gmail path), passing
  `{"action": "send_bulk", "messages": items}`.
- `m365_mail.OutlookMail` gains `send_bulk`: each message is signed, **one**
  approval card (`kind office_send`) shows every preview, then one
  `o365_send_mail` runs per message; a denied card sends nothing. `send_bulk`
  joins `WRITES`; `_MAX_BULK = 25` mirrors `email_tool._MAX_BULK`.
- Still unsupported for Outlook (office-connect limits, unchanged): `thread`,
  `star`/`unstar`, and `reply` `mode=draft`.

Verified: `tests/test_m365_mail.py` (**29**, +4 bulk/routing) with a stubbed
transport and approvals; full suite **1,533 passed, 5 failed** (the same five
pre-existing). Highest decision number was 0191, so this is 0192.
