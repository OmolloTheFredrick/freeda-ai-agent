"""Filesystem locations for Freeda's state.

Phase 0 of the implementation plan. Every later module obtains paths from here,
so tests can redirect everything with ``FREEDA_HOME`` and so private state is
created with tight permissions: 0700 directories, 0600 files, atomic writes.

Standard library only.
"""
from __future__ import annotations

import os
import tempfile
from pathlib import Path

DEFAULT_HOME = Path.home() / ".freeda"


def home() -> Path:
    """Freeda's state root: ``$FREEDA_HOME`` when set, else ``~/.freeda``."""
    raw = os.environ.get("FREEDA_HOME")
    return Path(raw).expanduser() if raw else DEFAULT_HOME


def principal_root(pid: str) -> Path:
    """Root directory for one principal, e.g. ``<home>/principals/owner``."""
    return home() / "principals" / pid


def ensure_private_dir(path: os.PathLike | str) -> Path:
    """Create ``path`` (and its parents) and force it to mode 0700."""
    p = Path(path)
    p.mkdir(parents=True, exist_ok=True)
    os.chmod(p, 0o700)
    return p


def write_private(path: os.PathLike | str, data: str | bytes) -> Path:
    """Atomically write ``data`` to ``path`` with mode 0600.

    The bytes land in a temp file beside the target and are moved into place
    with ``os.replace``, so a crash never leaves a half-written file and the
    final path is never briefly world-readable.
    """
    p = Path(path)
    ensure_private_dir(p.parent)
    binary = isinstance(data, (bytes, bytearray))
    fd, tmp = tempfile.mkstemp(dir=str(p.parent), prefix=f".{p.name}.", suffix=".tmp")
    try:
        if binary:
            with os.fdopen(fd, "wb") as fh:
                fh.write(data)
        else:
            with os.fdopen(fd, "w", encoding="utf-8") as fh:
                fh.write(data)
        os.chmod(tmp, 0o600)
        os.replace(tmp, p)
    except BaseException:
        try:
            os.unlink(tmp)
        except OSError:
            pass
        raise
    return p
