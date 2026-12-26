"""Gmail OAuth: a revoked/expired saved token must not crash the login.

Before the fix, ``authorize()`` refreshed the saved token without catching
``RefreshError``, so ``python gmail_client.py auth`` died before it could open the
browser. These tests pin the fall-through.
"""
from __future__ import annotations

import pytest

from freeda_app.integrations import gmail_client


class _DeadCreds:
    expired = True
    refresh_token = "refresh-token"
    valid = False

    def refresh(self, request):
        from google.auth.exceptions import RefreshError

        raise RefreshError("invalid_grant: Token has been expired or revoked.")


class _GoodCreds:
    valid = True

    def to_json(self):
        return "{}"


def _patch_dead_token(monkeypatch, tmp_path):
    token = tmp_path / "gmail_token.json"
    token.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(gmail_client, "token_path", lambda: token)
    monkeypatch.setattr(gmail_client, "_scopes_ok", lambda: True)

    import google.oauth2.credentials as goc

    class _Credentials:
        @classmethod
        def from_authorized_user_file(cls, path, scopes):
            return _DeadCreds()

    monkeypatch.setattr(goc, "Credentials", _Credentials)
    return token


def test_a_rejected_refresh_asks_for_reconnect(monkeypatch, tmp_path):
    """interactive=False raises ReauthRequired (a reconnect hint), not RefreshError."""
    _patch_dead_token(monkeypatch, tmp_path)
    with pytest.raises(gmail_client.ReauthRequired) as exc:
        gmail_client.authorize(interactive=False)
    assert "gmail_client.py auth" in str(exc.value)


def test_a_missing_token_is_a_plain_file_not_found(monkeypatch, tmp_path):
    """No token at all stays FileNotFoundError (there is nothing to reconnect)."""
    monkeypatch.setattr(gmail_client, "token_path", lambda: tmp_path / "missing.json")
    with pytest.raises(FileNotFoundError) as exc:
        gmail_client.authorize(interactive=False)
    assert "gmail_client.py auth" in str(exc.value)


def test_dead_token_starts_a_fresh_login(monkeypatch, tmp_path):
    """interactive=True discards the dead token and runs the browser flow."""
    token = _patch_dead_token(monkeypatch, tmp_path)
    secret = tmp_path / "secret.json"
    secret.write_text("{}", encoding="utf-8")
    monkeypatch.setattr(gmail_client, "client_secret_path", lambda: secret)

    from google_auth_oauthlib.flow import InstalledAppFlow

    class _Flow:
        def run_local_server(self, **kwargs):
            return _GoodCreds()

    monkeypatch.setattr(InstalledAppFlow, "from_client_secrets_file",
                        classmethod(lambda cls, *args, **kwargs: _Flow()))

    written = {}
    monkeypatch.setattr(gmail_client, "_write_private",
                        lambda path, text: written.update(path=path, text=text))

    creds = gmail_client.authorize(interactive=True)
    assert isinstance(creds, _GoodCreds)
    assert written["path"] == token  # the fresh token is persisted


def test_build_service_sets_a_timeout_and_uses_static_discovery(monkeypatch):
    """The Gmail service must bound the socket read and not download discovery."""
    sentinel = object()
    seen = {"calls": 0}

    class _Http:
        def __init__(self, timeout=None):
            seen["timeout"] = timeout

    class _Auth:
        def __init__(self, creds, http=None):
            seen["http"] = http

    def fake_build(name, version, **kwargs):
        seen["calls"] += 1
        seen["build"] = (name, version, kwargs)
        return sentinel

    import httplib2

    monkeypatch.setattr(httplib2, "Http", _Http)
    monkeypatch.setattr("google_auth_httplib2.AuthorizedHttp", _Auth)
    monkeypatch.setattr("googleapiclient.discovery.build", fake_build)
    monkeypatch.setattr(gmail_client, "authorize", lambda interactive=False: "CREDS")
    monkeypatch.setattr(gmail_client, "_SERVICE", None)

    first = gmail_client.build_service()
    second = gmail_client.build_service()          # cached per process

    assert first is sentinel and second is sentinel
    assert seen["calls"] == 1
    assert seen["timeout"] == gmail_client.HTTP_TIMEOUT     # a bound on the read
    assert seen["build"][2].get("static_discovery") is True
    assert seen["build"][2].get("cache_discovery") is False
    assert isinstance(seen["build"][2].get("http"), _Auth)  # the AuthorizedHttp