"""Phase 4: redaction rules and the allowlist (Appendix D)."""
from __future__ import annotations

from freeda_core import redact


def test_provider_api_key_redacted():
    safe, counts = redact.redact("here is sk-abcdef0123456789ABCDEF ok")
    assert "sk-abcdef0123456789ABCDEF" not in safe
    assert "[REDACTED:api_key]" in safe
    assert counts == {"api_key": 1}


def test_github_and_slack_and_aws_keys_redacted():
    text = ("ghp_" + "a" * 36 + " xoxb-1234567890-abcdef "
            "AKIAIOSFODNN7EXAMPLE")
    safe, counts = redact.redact(text)
    assert counts.get("api_key") == 3
    assert "ghp_" not in safe and "xoxb-" not in safe and "AKIA" not in safe


def test_bot_token_redacted():
    safe, counts = redact.redact("TELEGRAM_BOT_TOKEN=12345678:AAbbCCddEEffGGhhIIjjKKllMMnnOOpp")
    assert counts.get("bot_token") == 1
    assert "12345678:AAbbCC" not in safe


def test_authorization_header_keeps_scheme():
    safe, counts = redact.redact("Authorization: Bearer abcdef1234567890xyz")
    assert counts.get("auth") == 1
    assert "Bearer [REDACTED:auth]" in safe
    assert "abcdef1234567890xyz" not in safe


def test_env_assignment_redacts_value_only():
    safe, counts = redact.redact("export MY_API_KEY=super-secret-value\n")
    assert counts.get("env") == 1
    assert "MY_API_KEY=[REDACTED:env]" in safe
    assert "super-secret-value" not in safe


def test_private_key_block_redacted_whole():
    block = ("-----BEGIN RSA PRIVATE KEY-----\nMIIEowIBAAKCAQEA\n"
             "-----END RSA PRIVATE KEY-----")
    safe, counts = redact.redact(f"before\n{block}\nafter")
    assert counts.get("private_key") == 1
    assert "MIIEowIBAAKCAQEA" not in safe
    assert safe.startswith("before") and safe.endswith("after")


def test_jira_credential_gets_its_own_placeholder():
    safe, counts = redact.redact("JIRA_TOKEN=abcd1234efgh5678")
    assert counts.get("credential") == 1
    assert "JIRA_TOKEN=[REDACTED:credential]" in safe
    assert "abcd1234efgh5678" not in safe


def test_high_entropy_beside_trigger_redacted():
    secret = "aB3dE6gH9jK2mN5pQ8rS1tU4vW7xY0zC2bD5fG8"
    safe, counts = redact.redact(f"the access token is {secret}")
    assert counts.get("secret") == 1
    assert secret not in safe


def test_code_identifiers_and_paths_beside_trigger_are_not_redacted():
    # A snake_case identifier with no digits, and a file path, are not secrets.
    line = ("the token helper is get_user_access_token_from_cache_v2 and the "
            "token file is /Users/me/project/config/settings.json")
    safe, counts = redact.redact(line)
    assert "get_user_access_token_from_cache_v2" in safe
    assert "/Users/me/project/config/settings.json" in safe
    assert not counts.get("secret")


def test_low_entropy_repeated_blob_not_redacted():
    safe, counts = redact.redact("token " + "ab12" * 8)
    assert "ab12ab12ab12" in safe
    assert not counts.get("secret")


def test_allowlist_spares_git_sha_and_uuid():
    sha = "d670460b4b4aece5915caf5c68d12f560a9fe3e4"
    uuid = "123e4567-e89b-12d3-a456-426614174000"
    safe, counts = redact.redact(f"commit {sha} and id {uuid} are fine")
    assert sha in safe
    assert uuid in safe
    assert not counts


def test_ordinary_text_untouched():
    text = "Let's meet at 4pm to review the quarterly numbers."
    safe, counts = redact.redact(text)
    assert safe == text
    assert counts == {}


def test_scan_reports_counts_not_values():
    counts = redact.scan("token sk-abcdef0123456789ABCDEF and more sk-0123456789abcdefABCDEF")
    assert counts == {"api_key": 2}
    assert all(isinstance(v, int) for v in counts.values())
