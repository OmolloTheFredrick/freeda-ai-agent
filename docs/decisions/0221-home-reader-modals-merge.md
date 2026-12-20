# 0221: Home reader modals + Ask Freeda — merging the Downloads improvement folder

- Date: 2026-12-17
- Status: confirmed
- Source: the owner asked to merge
  `~/Downloads/claude-workspace-home-modal-improv` onto
  `feat/workspace-home-improvements`.

## Question

How should the Home "reader modals + Ask Freeda" improvements be merged, and what
must be corrected before they can ship?

## Finding

- The folder is three modified copies: `workspace_home_claude_1.html` (Home page;
  +1205/−12 on this branch), `workspace-improved_1.py` (improved host; +128) and
  `workspace_improvements.html` (improved host page; +38/−1).
- The Home page keeps all **40 `<!--FREEDA_*-->` placeholders** that
  `WorkspaceApi.home_html()` replaces, so the string-patching is intact. The static
  Ihsan section is unchanged (the folder's `IHSAN_*` markers are inert on this
  branch, which has no demo injector).
- **The folder's panel was not read-only.** `assist_ask` set
  `api.chat_modes = {"chat"}`; `ide.Api.chat` runs the agent loop with tools filtered
  by mode (`ide.py:409,421`), and chat mode exposes `exec`, `email`, `calendar` and
  more. The item text is untrusted, so that was a prompt-injection surface.
- **The folder's full-email read could not work.** `inbox_message` scanned methods
  by name and passed only a string id, preferring `threadId`; the real readers are
  `gmail_tool.GmailTool._get_message` and `m365_mail.OutlookMail._read_one`.

## Consequence

- Merged the three files onto `feat/workspace-home-improvements`.
- **Fix 1 — read-only:** the item panel now uses `chat_modes={"guest"}` (no tools, no
  memory), so it can only talk about the item.
- **Fix 2 — real reader:** `inbox_message` now takes the row's `data-*` ref,
  dispatches by source (Gmail or Outlook), and falls back to the inbox snippet when
  nothing resolves.
- No `ihsan_dashboard` regression here (this branch has no such handler).
- Tests: `tests/test_workspace_improved.py` **49 passed / 3 failed** (the same three
  pre-existing failures at baseline); Home-related tests **117 passed**.
- The owner restarts the **improved workspace** to test; the live `workspace.py`
  shell was not changed.

Highest decision on this branch was 0203; 0221 avoids collision with the in-flight
branches that hold 0214–0220.