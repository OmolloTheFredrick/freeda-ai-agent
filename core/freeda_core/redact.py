"""Secret redaction (Phase 4 of the implementation plan).

Tool outputs carry API keys, bot tokens and ``.env`` lines, and the archive's
FTS index would otherwise make them searchable. :func:`redact` applies an
ordered list of patterns to text before it is stored and replaces each match
with a typed placeholder, never dropping it silently. :func:`scan` reports
counts and offsets only — never the matched values — so the one-time scan can
run over old transcripts without printing secrets.

Patterns live here, in one file, with positive and negative tests in
``tests/test_redact.py``. A deliberate allowlist keeps ordinary hashes, git
SHAs and UUIDs from being mangled by the high-entropy rule.

Standard library only.
"""
from __future__ import annotations

import math
import re
from typing import Iterable

# --------------------------------------------------------------------------- placeholders

API_KEY = "api_key"
BOT_TOKEN = "bot_token"
AUTH = "auth"
ENV = "env"
PRIVATE_KEY = "private_key"
SECRET = "secret"
CREDENTIAL = "credential"

CLASSES = (API_KEY, BOT_TOKEN, AUTH, ENV, PRIVATE_KEY, SECRET, CREDENTIAL)


def _ph(kind: str) -> str:
    return f"[REDACTED:{kind}]"


# --------------------------------------------------------------------------- allowlist

#: Values that look high-entropy but are ordinary: content hashes, git SHAs,
#: UUIDs and short hex ids. Matched before the high-entropy rule fires.
_UUID_RE = re.compile(
    r"^[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-"
    r"[0-9a-fA-F]{4}-[0-9a-fA-F]{12}$"
)
_HEX_RE = re.compile(r"^[0-9a-fA-F]+$")

#: Trigger words the high-entropy rule needs on the same line.
_TRIGGER_RE = re.compile(
    r"\b(?:token|secret|passwd|password|api[_-]?key|access[_-]?key|"
    r"client[_-]?secret|credential|bearer)\b",
    re.IGNORECASE,
)

#: Candidate high-entropy blob beside a trigger word.
_BLOB_RE = re.compile(r"[A-Za-z0-9+/=_-]{32,}")


def is_allowlisted(value: str) -> bool:
    """True for hashes, git SHAs and UUIDs that the high-entropy rule spares."""
    text = str(value or "")
    if _UUID_RE.match(text):
        return True
    if _HEX_RE.match(text) and len(text) in (32, 40, 64):
        return True
    return False


# --------------------------------------------------------------------------- patterns

# Ordered: earlier patterns win, so a private-key block is not chewed by the
# generic env rule, and Jira credentials keep their own typed placeholder.
_PATTERNS: tuple[tuple[str, re.Pattern[str], str], ...] = (
    (
        PRIVATE_KEY,
        re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----.*?"
                   r"-----END [A-Z0-9 ]*PRIVATE KEY-----", re.DOTALL),
        _ph(PRIVATE_KEY),
    ),
    (
        AUTH,
        re.compile(r"(?i)\b(?P<scheme>Bearer|Basic)\s+[A-Za-z0-9._~+/=-]{8,}"),
        lambda m: f"{m.group('scheme')} {_ph(AUTH)}",
    ),
    (
        API_KEY,
        re.compile(
            r"\b(?:"
            r"sk-(?:ant-)?[A-Za-z0-9_-]{16,}"
            r"|key-[A-Za-z0-9_-]{16,}"
            r"|AKIA[0-9A-Z]{16}"
            r"|gh[pousr]_[A-Za-z0-9]{20,}"
            r"|xox[baprs]-[A-Za-z0-9-]{10,}"
            r")\b"
        ),
        _ph(API_KEY),
    ),
    (
        BOT_TOKEN,
        re.compile(r"\b[0-9]{8,12}:[A-Za-z0-9_-]{30,}\b"),
        _ph(BOT_TOKEN),
    ),
    (
        CREDENTIAL,
        # Jira-style credentials read from the environment.
        re.compile(
            r"(?im)^([ \t]*(?:export[ \t]+)?JIRA_[A-Z0-9_]*(?:TOKEN|EMAIL|"
            r"API_TOKEN|SECRET)[A-Z0-9_]*[ \t]*=[ \t]*)((?!\[REDACTED:)\S+)"
        ),
        lambda m: f"{m.group(1)}{_ph(CREDENTIAL)}",
    ),
    (
        ENV,
        # KEY=VALUE whose name contains TOKEN/SECRET/PASSWORD/KEY.
        re.compile(
            r"(?im)^([ \t]*(?:export[ \t]+)?[A-Za-z_][A-Za-z0-9_]*"
            r"(?:TOKEN|SECRET|PASSWD|PASSWORD|KEY)[A-Za-z0-9_]*[ \t]*=[ \t]*)"
            r"((?!\[REDACTED:)\S+)"
        ),
        lambda m: f"{m.group(1)}{_ph(ENV)}",
    ),
)


# --------------------------------------------------------------------------- API

def _entropy(value: str) -> float:
    """Shannon entropy in bits per character."""
    if not value:
        return 0.0
    counts: dict[str, int] = {}
    for char in value:
        counts[char] = counts.get(char, 0) + 1
    total = len(value)
    return -sum((n / total) * math.log2(n / total) for n in counts.values())


def is_secret_blob(blob: str) -> bool:
    """True when a 32+ char blob looks like a secret, not a code artifact.

    Precision guards keep ordinary code out: pure hex/UUIDs are allowlisted,
    paths (a ``/``) are skipped, and a blob must carry digits, at least two
    character classes and high enough entropy. A random API key or base64
    secret clears these; English identifiers, slugs and paths do not.
    """
    if len(blob) < 32 or is_allowlisted(blob):
        return False
    if "/" in blob or "\\" in blob or "://" in blob:
        return False
    if blob[0] in "._-":
        return False
    # snake_case code identifiers (a common false positive beside "token"/"key"
    # in test names and symbols) are not secrets.
    if blob.count("_") >= 2 and re.fullmatch(r"[A-Za-z0-9_]+", blob):
        return False
    classes = sum((any(c.islower() for c in blob),
                   any(c.isupper() for c in blob),
                   any(c.isdigit() for c in blob)))
    if classes < 2 or not any(c.isdigit() for c in blob):
        return False
    # Real base64/hex secrets sit near 5 bits/char; English identifiers and
    # slugs sit near 3.5–4.0, so 4.2 keeps the false-positive rate low.
    return _entropy(blob) >= 4.2


def _high_entropy(text: str, counts: dict[str, int]) -> str:
    """Redact 32+ char high-entropy blobs that sit next to a trigger word."""
    if not _TRIGGER_RE.search(text):
        return text

    def repl(match: re.Match[str]) -> str:
        blob = match.group(0)
        if not is_secret_blob(blob):
            return blob
        counts[SECRET] = counts.get(SECRET, 0) + 1
        return _ph(SECRET)

    # Only lines that carry a trigger word are considered.
    out: list[str] = []
    for line in text.splitlines(keepends=True):
        if _TRIGGER_RE.search(line):
            line = _BLOB_RE.sub(repl, line)
        out.append(line)
    return "".join(out)


def redact(text: str) -> tuple[str, dict[str, int]]:
    """Return ``(redacted_text, counts_by_class)``.

    ``counts`` only ever holds class names and integers, never a secret.
    """
    if text is None:
        return "", {}
    result = str(text)
    counts: dict[str, int] = {}
    for kind, pattern, repl in _PATTERNS:
        result, found = pattern.subn(repl, result)
        if found:
            counts[kind] = counts.get(kind, 0) + found
    result = _high_entropy(result, counts)
    return result, counts


def scan(text: str) -> dict[str, int]:
    """Count the secrets :func:`redact` would remove, without returning them."""
    return redact(text)[1]


def redact_lines(lines: Iterable[str]) -> tuple[list[str], dict[str, int]]:
    """Redact an iterable of lines; return the lines plus a merged count."""
    out: list[str] = []
    total: dict[str, int] = {}
    for line in lines:
        safe, counts = redact(line)
        out.append(safe)
        for kind, n in counts.items():
            total[kind] = total.get(kind, 0) + n
    return out, total


def total(counts: dict[str, int]) -> int:
    return sum(int(v) for v in (counts or {}).values())
