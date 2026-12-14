# 0195: Gmail reads time out — bound the socket and retry once

- Date: 2026-12-14
- Status: accepted
- Source: the owner reported the Home widget showing
  "Could not read Gmail: TimeoutError: The read operation timed out"

## Question

Why do Gmail reads intermittently fail with a socket timeout, and how should the client be built?

## Finding

- `gmail_client.build_service()` built the service with
  `build("gmail", "v1", credentials=creds, cache_discovery=False)` and **passed no HTTP client**,
  so the Gmail socket had **no explicit timeout**. A stalled read then raised an unbounded
  `TimeoutError: The read operation timed out` (`socket.getdefaulttimeout()` is `None` in the
  venv), and the callers had no retry — the Home widget surfaced it as
  "Could not read Gmail: …" on every refresh until it happened to succeed.
- Passing an explicit
  `google_auth_httplib2.AuthorizedHttp(creds, httplib2.Http(timeout=N))` with
  `static_discovery=True` builds the service in ~0 s (no discovery download) and bounds the read
  (verified live 2026-12-14: build 0.00 s, list 0.6 s).

## Consequence

- `gmail_client.build_service()` now wraps the credentials in
  `google_auth_httplib2.AuthorizedHttp(creds, httplib2.Http(timeout=HTTP_TIMEOUT))` (`HTTP_TIMEOUT`
  = 20 s) and builds with `static_discovery=True, cache_discovery=False`, falling back to the
  cached discovery doc if the static one is absent. Every Gmail call (widget, tool, notices) is
  now bounded.
- `gmail_inbox.fetch()` retries once (`_FETCH_ATTEMPTS = 2`) so a transient stall recovers instead
  of surfacing an error.

Verified: `tests/test_gmail_auth.py` and `tests/test_home_inbox.py` (**20**) with a fake service
that times out once; a live fetch (3.7 s, 5 rows); full suite **1,531 passed, 5 failed** (the same
five pre-existing). Highest decision on this branch was 0191; 0192–0194 are held by in-flight
branches, so this is 0195.
