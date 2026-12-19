"""Gmail API access for Freeda: OAuth setup, token storage, and a lazy service.

The tool in ``gmail_tool.py`` uses this module; this file owns everything about
getting *authorized*, so the tool only deals with mail.

Setup (once)
------------
1. Download an OAuth **Desktop app** client secret from Google Cloud Console
   (enable the Gmail API), then put it in the repo's ``.secrets/`` folder
   (gitignored), or at ``~/.freeda/gmail_client_secret.json``.

   Search order (first match wins):

       $FREEDA_GMAIL_CLIENT_SECRET
       <repo>/.secrets/gmail_client_secret.json
       <repo>/.secrets/client_secret*.json
       ~/.freeda/gmail_client_secret.json
       <repo>/.local/gmail_client_secret.json
       <repo>/.local/client_secret*.json
       <repo>/credentials.json

2. Authorize once, interactively, so a browser can open:

       python gmail_client.py auth

   That writes ``~/.freeda/gmail_token.json`` (mode 0600). The refresh token in
   it is enough for Freeda to keep working with no further prompts. Re-run
   ``auth`` only if you add scopes or revoke access.

Scopes requested (one scope covers everything the tool does):

    gmail.modify  read, compose and send, and change labels (archive,
                  mark read, move to Trash). It cannot permanently delete.

Nothing here is imported at module load in a way that breaks the agent when the
Google libraries are absent; the imports stay inside the functions that need
them, and :func:`is_configured` reports readiness instead of raising.
"""
from __future__ import annotations

import json
import os
import sys
import threading
from pathlib import Path
from typing import Optional

SCOPES = [
    "https://www.googleapis.com/auth/gmail.modify",
]

#: Google Calendar needs its own (read-only) scope. Kept separate from ``SCOPES``
#: so a Gmail-only token keeps working; Calendar shows a reconnect hint until the
#: owner re-consents (``python gmail_client.py auth`` grants both).
CALENDAR_SCOPES = [
    "https://www.googleapis.com/auth/calendar.readonly",
]

#: What ``python gmail_client.py auth`` asks for: one consent grants both surfaces.
ALL_SCOPES = SCOPES + CALENDAR_SCOPES


class ReauthRequired(RuntimeError):
    """The saved token exists but its sign-in was rejected (revoked or expired).

    Raised by :func:`authorize` when signing in again is the only fix, so a caller
    can show a "reconnect Gmail" hint instead of a raw read error. A missing token
    is still a plain :class:`FileNotFoundError`.
    """


#: The user-facing text for :class:`ReauthRequired` (shown by the Home inbox).
REAUTH_HINT = (
    "Gmail needs reconnecting: the saved sign-in was rejected or expired. "
    "Run `python gmail_client.py auth` on the Mac to sign in again."
)

#: The user-facing text when the saved token lacks the Calendar scope (shown by the
#: Home calendar widget / the `calendar` tool's Google source).
CALENDAR_REAUTH_HINT = (
    "Google Calendar needs connecting: the saved Google sign-in does not include "
    "calendar.readonly. Run `python gmail_client.py auth` on the Mac to grant it."
)

CLIENT_SECRET_ENV = "FREEDA_GMAIL_CLIENT_SECRET"
TOKEN_ENV = "FREEDA_GMAIL_TOKEN"

#: Seconds a Gmail HTTP call may block before it fails. Without this a stalled
#: socket read raises an unbounded TimeoutError (the Home widget and the notice
#: loop then wedge); with it, a read fails fast and the caller can retry.
HTTP_TIMEOUT = 20.0

# The Gmail discovery document is large; build the service once per process.
_SERVICE_LOCK = threading.Lock()
_SERVICE = None
# The cached service's HTTP client, kept so reset_service() can close its
# keep-alive sockets before a fresh one is built.
_SERVICE_HTTP: object = None

# The Calendar v3 service is separate (its own scope and discovery document).
_CALENDAR_LOCK = threading.Lock()
_CALENDAR_SERVICE = None


def _repo_dir() -> Path:
    from freeda_app.paths import repo_root
    return repo_root()


def client_secret_candidates() -> list[Path]:
    """All places a client-secret file may live, in precedence order.

    Google downloads the file as ``client_secret_<id>.apps.googleusercontent.com.json``,
    so each folder is also globbed for that name.
    """
    paths: list[Path] = []
    override = os.environ.get(CLIENT_SECRET_ENV)
    if override:
        paths.append(Path(override).expanduser())
    repo = _repo_dir()
    for folder in (repo / ".secrets", repo / ".local"):
        paths.append(folder / "gmail_client_secret.json")
        paths.extend(sorted(folder.glob("client_secret*.json")))
    paths.append(Path.home() / ".freeda" / "gmail_client_secret.json")
    paths.append(repo / "credentials.json")
    return paths


def client_secret_path() -> Optional[Path]:
    """The first existing client-secret file, or None."""
    for path in client_secret_candidates():
        if path.is_file():
            return path
    return None


def token_path() -> Path:
    override = os.environ.get(TOKEN_ENV)
    if override:
        return Path(override).expanduser()
    return Path.home() / ".freeda" / "gmail_token.json"


def _libraries_available() -> tuple[bool, str]:
    try:
        import google.auth  # noqa: F401
        import googleapiclient.discovery  # noqa: F401
        from google.oauth2.credentials import Credentials  # noqa: F401
    except Exception as exc:  # pragma: no cover - depends on the environment
        return False, (
            "Google API libraries are not installed: "
            f"{type(exc).__name__}: {exc}. Install them with "
            "`pip install google-api-python-client google-auth-oauthlib`."
        )
    return True, ""


def token_scopes() -> set[str]:
    """The scopes actually recorded in the saved token.

    ``Credentials.scopes`` cannot be trusted for this check: google-auth fills
    it from the ``scopes`` argument passed to ``from_authorized_user_file``, so
    it echoes back what we asked for rather than what the user granted.
    """
    try:
        data = json.loads(token_path().read_text())
    except (OSError, ValueError):
        return set()
    scopes = data.get("scopes")
    if isinstance(scopes, str):
        scopes = [scopes]
    return {str(scope) for scope in (scopes or [])}


def _scopes_ok() -> bool:
    return set(SCOPES).issubset(token_scopes())


def calendar_scopes_ok() -> bool:
    """True when the saved token carries the Calendar read scope."""
    return set(CALENDAR_SCOPES).issubset(token_scopes())


def _save_token(creds) -> None:
    """Persist a token without letting our scope list overwrite what was granted."""
    fresh = json.loads(creds.to_json())
    recorded = token_scopes()
    if recorded:
        fresh["scopes"] = sorted(recorded)
    _write_private(token_path(), json.dumps(fresh, indent=2))


def is_configured() -> bool:
    """True when the libraries are importable, a client secret exists, and the
    saved token actually carries the scopes the tool needs."""
    ok, _ = _libraries_available()
    if not ok or client_secret_path() is None:
        return False
    return token_path().is_file() and _scopes_ok()


def setup_hint() -> str:
    """A short, actionable reason the tool cannot run yet."""
    ok, why = _libraries_available()
    if not ok:
        return why
    if client_secret_path() is None:
        wanted = client_secret_candidates()[0]
        return (
            "Gmail is not set up yet: no OAuth client-secret file found. "
            f"Download a Desktop-app client secret from Google Cloud Console "
            f"(Gmail API enabled) and save it as {wanted}, then run "
            "`python gmail_client.py auth` once. Checked: "
            + ", ".join(str(p) for p in client_secret_candidates())
            + "."
        )
    if not token_path().is_file():
        return (
            f"Gmail has a client secret but no saved token yet. Run "
            f"`python gmail_client.py auth` once to authorize; the token is "
            f"written to {token_path()}."
        )
    if not _scopes_ok():
        granted = ", ".join(sorted(token_scopes())) or "none recorded"
        return (
            "Gmail's saved token is missing a scope Freeda now needs "
            f"({', '.join(SCOPES)}). Granted: {granted}. Run "
            "`python gmail_client.py auth` once to re-authorize."
        )
    return ""


def calendar_configured() -> bool:
    """True when the Google libraries, a client secret and the Calendar scope exist."""
    ok, _ = _libraries_available()
    if not ok or client_secret_path() is None:
        return False
    return token_path().is_file() and calendar_scopes_ok()


def calendar_setup_hint() -> str:
    """A short, actionable reason Google Calendar cannot be read yet."""
    ok, why = _libraries_available()
    if not ok:
        return why
    if client_secret_path() is None:
        wanted = client_secret_candidates()[0]
        return (
            "Google is not set up yet: no OAuth client-secret file found. "
            f"Download a Desktop-app client secret from Google Cloud Console "
            f"(Gmail and Calendar APIs enabled) and save it as {wanted}, then run "
            "`python gmail_client.py auth` once."
        )
    if not token_path().is_file():
        return (
            "Google has no saved token yet. Run `python gmail_client.py auth` once "
            "to authorize; the token is written to "
            f"{token_path()}."
        )
    if not calendar_scopes_ok():
        granted = ", ".join(sorted(token_scopes())) or "none recorded"
        return (
            "Google Calendar needs the calendar.readonly scope "
            f"({', '.join(CALENDAR_SCOPES)}). Granted: {granted}. Run "
            "`python gmail_client.py auth` once to grant it."
        )
    return ""


def _write_private(path: Path, text: str) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd = os.open(path, os.O_CREAT | os.O_WRONLY | os.O_TRUNC, 0o600)
    try:
        os.write(fd, text.encode("utf-8"))
    finally:
        os.close(fd)
    os.chmod(path, 0o600)


def authorize(interactive: bool = True, port: int = 0, scopes: Optional[list[str]] = None):
    """Run the installed-app OAuth flow and persist the token.

    ``interactive=False`` only loads an existing token (refreshing it when
    needed); it raises :class:`ReauthRequired` when the saved sign-in was rejected,
    and :class:`FileNotFoundError` when there is no token at all.

    ``scopes`` selects what the token must cover (default :data:`SCOPES`, Gmail).
    Pass :data:`CALENDAR_SCOPES` for the Calendar service, or :data:`ALL_SCOPES`
    (as ``auth`` does) to grant both in one consent.
    """
    from google.auth.exceptions import RefreshError
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow

    requested = list(scopes) if scopes else list(SCOPES)
    token = token_path()
    creds = None
    reauth = False
    # Only reuse a token whose recorded scopes cover what we need; a token from
    # before a scope change is still "valid", but cannot do the new work.
    reuse = (_scopes_ok() if requested == list(SCOPES)
             else set(requested).issubset(token_scopes()))
    if token.is_file() and reuse:
        try:
            creds = Credentials.from_authorized_user_file(str(token), requested)
        except (OSError, ValueError):
            creds = None

    if creds and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except RefreshError:
            # Expired, revoked, or issued for a different OAuth client: the saved
            # token is unusable, so surface a reconnect hint (interactively, fall
            # through to a fresh login rather than dying before the browser step).
            creds = None
            reauth = True
    if creds and creds.valid:
        _save_token(creds)
        return creds

    if not interactive:
        if reauth:
            raise ReauthRequired(REAUTH_HINT)
        raise FileNotFoundError(
            f"no usable Google token at {token} for scopes {requested}; "
            "run `python gmail_client.py auth`"
        )

    secret = client_secret_path()
    if secret is None:
        raise FileNotFoundError(
            "no OAuth client-secret file found; checked: "
            + ", ".join(str(p) for p in client_secret_candidates())
        )
    flow = InstalledAppFlow.from_client_secrets_file(str(secret), requested)
    creds = flow.run_local_server(port=port, prompt="consent")
    _write_private(token, creds.to_json())
    return creds


def build_service():
    """A Gmail v1 service object, built once and cached per process.

    Uses the bundled (static) discovery document so ``build`` never downloads the
    large discovery document on a slow link, and an explicit socket timeout so a
    stalled Gmail call fails in ``HTTP_TIMEOUT`` seconds instead of hanging the
    calling thread (the Home widget and the notice loop must not wedge).
    """
    global _SERVICE, _SERVICE_HTTP
    with _SERVICE_LOCK:
        if _SERVICE is not None:
            return _SERVICE
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp
        from googleapiclient.discovery import build

        creds = authorize(interactive=False)
        http = AuthorizedHttp(creds, http=httplib2.Http(timeout=HTTP_TIMEOUT))
        _SERVICE_HTTP = http
        try:
            _SERVICE = build("gmail", "v1", http=http, static_discovery=True,
                             cache_discovery=False)
        except Exception:  # noqa: BLE001 - fall back to the cached discovery doc
            _SERVICE = build("gmail", "v1", http=http, cache_discovery=True)
        return _SERVICE


def reset_service() -> None:
    """Drop the cached Gmail service so the next call opens a fresh connection.

    A long-lived ``httplib2`` keep-alive socket can be closed by the server while
    it sits idle; reusing it raises an SSL "record layer failure" and httplib2
    does not always recover on its own, so every later read fails until a new
    client is built. Closing the cached HTTP client and clearing the cache makes
    the caller's next attempt start a new connection. Never raises.
    """
    global _SERVICE, _SERVICE_HTTP
    with _SERVICE_LOCK:
        http, _SERVICE, _SERVICE_HTTP = _SERVICE_HTTP, None, None
    closer = getattr(getattr(http, "http", http), "close", None)
    if callable(closer):
        try:
            closer()
        except Exception:  # noqa: BLE001 - closing is best-effort
            pass


def build_calendar_service():
    """A Google Calendar v3 service object, built once and cached per process.

    Uses the Calendar read scope and the same bounded HTTP client and static
    discovery document as :func:`build_service`, so a Calendar read never hangs.
    """
    global _CALENDAR_SERVICE
    with _CALENDAR_LOCK:
        if _CALENDAR_SERVICE is not None:
            return _CALENDAR_SERVICE
        import httplib2
        from google_auth_httplib2 import AuthorizedHttp
        from googleapiclient.discovery import build

        creds = authorize(interactive=False, scopes=CALENDAR_SCOPES)
        http = AuthorizedHttp(creds, http=httplib2.Http(timeout=HTTP_TIMEOUT))
        try:
            _CALENDAR_SERVICE = build("calendar", "v3", http=http,
                                      static_discovery=True, cache_discovery=False)
        except Exception:  # noqa: BLE001 - fall back to the cached discovery doc
            _CALENDAR_SERVICE = build("calendar", "v3", http=http, cache_discovery=True)
        return _CALENDAR_SERVICE


def profile() -> dict:
    """The authenticated user's Gmail profile (mainly ``emailAddress``)."""
    return build_service().users().getProfile(userId="me").execute()


def _cmd_auth() -> int:
    ok, why = _libraries_available()
    if not ok:
        print(why, file=sys.stderr)
        return 1
    secret = client_secret_path()
    if secret is None:
        print(
            "No OAuth client-secret file found. Checked:\n  "
            + "\n  ".join(str(p) for p in client_secret_candidates()),
            file=sys.stderr,
        )
        return 1
    print(f"Using client secret: {secret}", flush=True)
    creds = authorize(interactive=True, scopes=ALL_SCOPES)
    who = ""
    try:
        who = profile().get("emailAddress", "")
    except Exception as exc:  # pragma: no cover - network dependent
        print(f"[warn] authorized, but could not read the profile: {exc}")
    token = token_path()
    print(f"Token saved to {token}" + (f" (mode {oct(token.stat().st_mode)[-3:]})" if token.exists() else ""))
    print(f"Gmail is ready{(' for ' + who) if who else ''}.", flush=True)
    return 0


def _cmd_status() -> int:
    hint = setup_hint()
    if hint:
        print(hint)
        return 1
    try:
        who = profile().get("emailAddress", "(unknown)")
    except Exception as exc:
        print(f"Token present but not usable: {type(exc).__name__}: {exc}")
        return 1
    print(f"Gmail is ready for {who}. Scopes: {', '.join(SCOPES)}")
    return 0


def main(argv: Optional[list[str]] = None) -> int:
    args = list(sys.argv[1:] if argv is None else argv)
    command = args[0] if args else "status"
    if command == "auth":
        return _cmd_auth()
    if command in ("status", "check"):
        return _cmd_status()
    print(f"usage: python {Path(__file__).name} [auth|status]", file=sys.stderr)
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
