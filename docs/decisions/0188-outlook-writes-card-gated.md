# 0188: Outlook writes are card-gated — and what office-connect does not support

- Date: 2026-12-11
- Status: accepted
- Source: slice 3 of the middle path (decision 0187); owner asked to proceed

## Question

How do the Outlook send / draft / reply / apply actions work, and which
office-connect limits shape them?

## Finding (real schemas from `tools/list`)

- `o365_send_mail {to[], subject, body}`; `o365_send_mail_draft {email_id}`;
  `o365_create_mail_draft {to[], subject, body?}`;
  `o365_reply_to_mail {email_id, body, reply_all?}` — **sends**;
  `o365_delete_mail {email_id}`; `o365_move_mail {email_id, destination}`;
  `o365_flag_mail_read {email_id, is_read}`;
  `o365_set_mail_categories {email_id, categories[]}`.
- **No conversation/thread endpoint**, and `o365_get_mails` needs explicit ids →
  a thread lookup is not possible.
- **`o365_get_profile` is broken** (returns "tool … failed", `isError=False`);
  `o365_check_connection` returns the same email/display_name and works.
- No star/unstar tool.

## Consequence

`send`, `draft`, `reply` and `apply` shipped (commit `7fd0f07`), each write
behind `approvals.request_approval` (`kind` `office_send` / `office_apply`) with
the signed preview on the card; a denied card runs nothing. Signature is added
through the shared `email_signature`.

- `draft` is created immediately (no card), matching Gmail.
- `reply` is **send-only**: office-connect's reply sends; there is no threaded
  reply-draft, so `mode=draft` is refused.
- `apply` maps `read`/`unread` → flag, `trash` → delete, `archive` →
  move("archive"), `label` → set_categories; `star`/`unstar` are refused.
- `thread` is refused with a clear message.
- `profile` uses `o365_check_connection`.

Verified: `tests/test_m365_mail.py` (**25**) with a stubbed transport and
approvals; one live read (search, profile) through the `email` tool; full suite
**1,506 passed, 5 failed** (the same five pre-existing). Highest decision number
was 0187, so this is 0188.
