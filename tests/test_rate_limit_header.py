"""A 429's own reset header reaches the cooldown, not a blind backoff.

OpenRouter answers a throttled free model with no ``Retry-After`` but an
``X-RateLimit-Reset`` epoch. Before this, the delay was "unknown" and ``brains``
fell back to 300s x 2^(failures-1); now the provider's reset is embedded in the
error so ``reset_at_from_error`` uses it exactly.
"""
from __future__ import annotations

import time

from freeda_app.runtime import local_qwen_client as lq
from freeda_app.runtime.brains import reset_at_from_error


class _Resp:
    def __init__(self, headers):
        self.headers = headers


class SdkError(Exception):
    """Stand-in for the OpenAI SDK: headers live on ``exc.response.headers``."""

    def __init__(self, headers):
        self.response = _Resp(headers)


class UrllibError(Exception):
    """Stand-in for ``urllib.error.HTTPError``: headers live on ``exc.headers``."""

    def __init__(self, headers):
        self.headers = headers


def test_x_ratelimit_reset_becomes_the_retry_delay():
    now = time.time()
    reset = int(now + 180)
    exc = SdkError({"X-RateLimit-Reset": str(reset), "X-RateLimit-Remaining": "0"})

    assert abs(int(lq._retry_after_seconds(exc)) - 180) <= 1
    assert lq._rate_limit_reset_hint(exc) == f" x-ratelimit-reset={reset}"


def test_millisecond_epoch_is_normalized():
    reset = int(time.time() + 120)
    exc = UrllibError({"x-ratelimit-reset": str(reset * 1000)})
    assert lq._rate_limit_reset_hint(exc) == f" x-ratelimit-reset={reset}"


def test_retry_after_still_wins_when_present():
    exc = SdkError({"Retry-After": "30"})
    assert lq._retry_after_seconds(exc) == "30"
    # A bare Retry-After is already parseable; no extra token is added.
    assert lq._rate_limit_reset_hint(exc) == ""


def test_no_headers_keeps_the_blind_backoff():
    exc = RuntimeError("429 too many requests")
    assert lq._retry_after_seconds(exc) == "unknown"
    assert lq._rate_limit_reset_hint(exc) == ""


def test_opencode_named_throttle_counts_as_rate_limited():
    # ``opencode run`` reports its own throttles by error name, with no space:
    # the real cause behind a "Provider returned error" exit. Without this the
    # code brain never rotates away from a throttled model.
    assert lq._is_rate_limit_error(
        RuntimeError("opencode error: AI.Error.RateLimit: Provider returned error"))


def test_a_plain_provider_error_is_not_rate_limited():
    assert not lq._is_rate_limit_error(
        RuntimeError("opencode error: Model unavailable: tokenharbor/x:free"))


def test_error_message_carries_a_parseable_reset():
    now = time.time()
    reset = int(now + 300)
    exc = SdkError({"X-RateLimit-Reset": str(reset)})

    err = lq._rate_limit_error("openrouter", "inclusionai/ling-3.2-flash:free", exc)
    assert "Rate limited by openrouter" in str(err)
    assert err.provider == "openrouter"
    assert abs(int(err.retry_after) - 300) <= 1
    # The whole point: brains ends the cooldown exactly when the header says.
    assert reset_at_from_error(str(err), now=now) == float(reset)


def test_urllib_style_headers_are_read_too():
    reset = int(time.time() + 90)
    exc = UrllibError({"X-RateLimit-Reset": str(reset)})
    assert lq._reset_epoch(exc.headers["X-RateLimit-Reset"]) == float(reset)
    assert f"x-ratelimit-reset={reset}" in lq._rate_limit_error("p", "m", exc).args[0]
