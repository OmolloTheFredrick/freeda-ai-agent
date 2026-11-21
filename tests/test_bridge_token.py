from __future__ import annotations

from freeda_core import bridge_token


# --- resolution order -------------------------------------------------------

def test_resolve_token_from_env(freeda_home):
    assert bridge_token.resolve_token(env={"FREEDA_MOBILE_TOKEN": "abc"}) == "abc"


def test_resolve_token_from_file(freeda_home):
    path = bridge_token.token_file_path(freeda_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("file-token\n", encoding="utf-8")
    assert bridge_token.resolve_token(env={}, home=freeda_home) == "file-token"


def test_env_wins_over_file(freeda_home):
    path = bridge_token.token_file_path(freeda_home)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("file-token", encoding="utf-8")
    got = bridge_token.resolve_token(
        env={"FREEDA_MOBILE_TOKEN": "env-token"}, home=freeda_home)
    assert got == "env-token"


def test_resolve_token_none_when_unset(freeda_home):
    assert bridge_token.resolve_token(env={}, home=freeda_home) is None


# --- constant-time comparison ----------------------------------------------

def test_token_matches_semantics():
    assert bridge_token.token_matches("abc", "abc") is True
    assert bridge_token.token_matches("abc", "abd") is False
    assert bridge_token.token_matches(None, "abc") is False
    assert bridge_token.token_matches("abc", None) is False
    assert bridge_token.token_matches("", "") is False
    assert bridge_token.token_matches("abc", "") is False


# --- rate limiting ----------------------------------------------------------

def test_rate_limiter_blocks_after_five_failures():
    now = [0.0]
    rl = bridge_token.RateLimiter(clock=lambda: now[0])
    for _ in range(4):
        rl.record_failure("1.2.3.4")
        assert rl.is_blocked("1.2.3.4") is False
    rl.record_failure("1.2.3.4")
    assert rl.is_blocked("1.2.3.4") is True


def test_rate_limiter_block_expires():
    now = [0.0]
    rl = bridge_token.RateLimiter(clock=lambda: now[0])
    for _ in range(5):
        rl.record_failure("1.2.3.4")
    assert rl.is_blocked("1.2.3.4") is True
    now[0] = 299.0
    assert rl.is_blocked("1.2.3.4") is True
    now[0] = 301.0
    assert rl.is_blocked("1.2.3.4") is False


def test_rate_limiter_old_failures_age_out():
    now = [0.0]
    rl = bridge_token.RateLimiter(clock=lambda: now[0])
    for _ in range(4):
        rl.record_failure("k")
    now[0] = 100.0  # the 60s window has passed
    rl.record_failure("k")
    assert rl.is_blocked("k") is False


def test_rate_limiter_success_clears():
    rl = bridge_token.RateLimiter()
    for _ in range(5):
        rl.record_failure("k")
    assert rl.is_blocked("k") is True
    rl.record_success("k")
    assert rl.is_blocked("k") is False


def test_create_token_command_names_the_file(freeda_home):
    cmd = bridge_token.create_token_command(freeda_home)
    assert str(bridge_token.token_file_path(freeda_home)) in cmd
