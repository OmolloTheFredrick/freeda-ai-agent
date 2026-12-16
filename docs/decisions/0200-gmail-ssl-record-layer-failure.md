# 0200: Gmail reads fail with an SSL "record layer failure" — serialize, rebuild, batch

- Date: 2026-12-16
- Status: accepted
- Source: the owner reported the Home inbox showing
  "Could not read Gmail: SSLError: [SSL] record layer failure (_ssl.c:2580)" on
  every refresh, cleared only by clicking Refresh by hand.

## Question

Why do Gmail reads intermittently fail with an SSL record-layer error, and how
should the read layer be made resilient so a transient failure neither persists
nor blanks the card?

## Finding

- `gmail_client.build_service()` caches **one** service per process (`_SERVICE`,
  `gmail_client.py`) wrapping **one** `httplib2.Http(timeout=HTTP_TIMEOUT)`
  (`build_service`). httplib2 keeps persistent keep-alive sockets and is not
  thread-safe: a socket reused after the server closed it, or touched by two
  callers at once, raises `SSL: record layer failure`.
- Several independent readers share that one client: the Home refresh
  (`workspace._inbox_cache_fetch` → `gmail_inbox.fetch`), the notices loop every
  `recent_notices.DEFAULT_INTERVAL` (900 s; `mobile_bridge._notices_loop` →
  `recent_notices.poll_and_emit` → `recent_updates.EmailSource.fetch` →
  `gmail_inbox.fetch`), the `email` tool (`gmail_tool.py`) and the career inbox
  (`freeda_core/career/inbox.py`).
- There was **no fetch mutex**: `_inbox_cache_fetch` locked only the cache dict,
  not the network read, so two refreshes (or a refresh and the notice loop) could
  use the client at once.
- A refused read **zeroed the cached rows** and set `status="ready"` with a fresh
  `at` (`workspace._inbox_cache_fetch`), so the widget rendered the raw reason
  (`gmail_inbox.error_note` → "Could not read Gmail: …") and the 120 s `_INBOX_TTL`
  suppressed an immediate retry — the error stuck until the next tick or a manual
  Refresh happened to get a fresh connection.
- The existing retry (`_FETCH_ATTEMPTS = 2`) reused the **same** client, so a dead
  keep-alive socket failed both times, and each fetch did 1 `list` + up to 15
  `get` = up to 16 HTTPS calls, widening the overlap window.
- Decision 0195 fixed the sibling failure (an unbounded socket timeout) on the
  same client; this is the next transport failure on it.

## Consequence

- `gmail_inbox.fetch()` serialises every read under a process-wide `_FETCH_LOCK`,
  so the Home refresh, the notices loop and `recent_updates` never share the
  client mid-request.
- On any non-auth exception (when it owns the client), `fetch()` calls the new
  `gmail_client.reset_service()` — which closes the cached HTTP client and clears
  the cache — before the retry, so attempt 2 opens a fresh connection. A
  caller-supplied `service` is left alone.
- `gmail_inbox._messages_metadata()` batches the metadata gets with
  `users.new_batch_http_request()` (one batch request instead of up to 15 gets),
  falling back to one get each when the service has no batch support (fakes).
- `workspace._inbox_cache_fetch()` keeps the **last good rows** on a failed read
  and only records the reason, so the widget shows "Gmail refresh failed: …" with
  the rows instead of blanking to "Could not read Gmail".
- Not changed: the `email` tool and the career inbox still build their own service
  without the lock (rare, user-initiated); Outlook's cache keeps its old behaviour.

Verified: `tests/test_home_inbox.py` (**+6**: serialize, rebuild-on-error, batch,
sequential fallback, keep-last-rows, `reset_service`) and `tests/test_gmail_auth.py`;
full suite **1,581 passed, 6 failed** (the same six pre-existing on `main`).
Highest decision on `main` was 0198; **0199 is held by the in-flight
`feat/task-planner-enhancements` branch**, so this is 0200.
