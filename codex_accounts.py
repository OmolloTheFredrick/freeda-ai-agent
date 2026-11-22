"""Rotate Freeda's Codex backend across ``codex-accounts`` aliases.

``codex-accounts`` keeps one ``auth.json`` snapshot per ChatGPT account in
``~/.codex-accounts/<alias>/`` and swaps it into the global ``~/.codex`` on
``use``. Freeda never swaps the global login. Instead each alias gets its own
``CODEX_HOME`` under ``~/.freeda/codex-homes/<alias>`` holding only that
account's ``auth.json``; every other entry is a symlink back into ``~/.codex``
so config, skills, plugins and threads stay shared (a thread started on one
account resumes on the next). The alias the desktop app is signed into
(``~/.codex-accounts/.current``) runs on plain ``~/.codex`` so the two never
hold diverging copies of one login.

Codex refreshes tokens in place, rotating the refresh token, so the alias
home's ``auth.json`` is copied back into the snapshot whenever it is newer.

Config (``~/.freeda/config.json``)::

    "codex_accounts": {"chain": ["frostykenya", "fredomollo-acc", ...]}

An empty or missing chain disables rotation (Codex uses ``~/.codex`` as is).
Cooldowns live in ``~/.freeda/codex-accounts-state.json``.
"""
from __future__ import annotations

import json
import os
import shutil
import tempfile
import time
from pathlib import Path
from typing import Any, Optional

QUOTA = "quota"
RATE = "rate"
AUTH = "auth"
RATE_COOLDOWN = 10 * 60
AUTH_COOLDOWN = 24 * 3600
QUOTA_FALLBACK = 3600


def _freeda_dir() -> Path:
    return Path.home() / ".freeda"


def switch_root() -> Path:
    return Path(os.environ.get("CODEX_SWITCH_HOME") or Path.home() / ".codex-accounts").expanduser()


def codex_home() -> Path:
    return Path(os.environ.get("CODEX_HOME") or Path.home() / ".codex").expanduser()


def homes_root() -> Path:
    return _freeda_dir() / "codex-homes"


def _config_path() -> Path:
    return _freeda_dir() / "config.json"


def _state_path() -> Path:
    return _freeda_dir() / "codex-accounts-state.json"


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text())
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict[str, Any]) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, tmp = tempfile.mkstemp(dir=path.parent, prefix=f".{path.name}.")
    with os.fdopen(fd, "w") as fh:
        json.dump(data, fh, indent=2)
        fh.write("\n")
    os.replace(tmp, path)


# -- accounts / chain ---------------------------------------------------------
def aliases() -> list[str]:
    """Aliases saved by ``codex-accounts`` (each has an auth.json)."""
    root = switch_root()
    try:
        return sorted(p.name for p in root.iterdir()
                      if p.is_dir() and not p.name.startswith(".") and (p / "auth.json").is_file())
    except OSError:
        return []


def desktop_alias() -> str:
    """The alias ``codex-accounts`` last swapped into ``~/.codex``."""
    try:
        return (switch_root() / ".current").read_text().strip()
    except OSError:
        return ""


def chain() -> list[str]:
    block = _read(_config_path()).get("codex_accounts") or {}
    raw = block.get("chain") if isinstance(block, dict) else None
    known = set(aliases())
    return [a for a in raw if isinstance(a, str) and a in known] if isinstance(raw, list) else []


def configured_chain() -> list[str]:
    block = _read(_config_path()).get("codex_accounts") or {}
    raw = block.get("chain") if isinstance(block, dict) else None
    return [a for a in raw if isinstance(a, str)] if isinstance(raw, list) else []


def set_chain(names: list[str]) -> list[str]:
    known = set(aliases())
    unknown = [n for n in names if n not in known]
    if unknown:
        raise ValueError(f"unknown codex-accounts alias(es): {', '.join(unknown)}")
    seen: list[str] = []
    for n in names:
        if n not in seen:
            seen.append(n)
    cfg = _read(_config_path())
    block = cfg.get("codex_accounts") if isinstance(cfg.get("codex_accounts"), dict) else {}
    block["chain"] = seen
    cfg["codex_accounts"] = block
    _write(_config_path(), cfg)
    return seen


def enabled() -> bool:
    return bool(chain())


# -- cooldowns ----------------------------------------------------------------
def _state() -> dict[str, Any]:
    return _read(_state_path())


def cooldowns() -> dict[str, dict[str, Any]]:
    block = _state().get("cooldowns")
    return block if isinstance(block, dict) else {}


def cooling(alias: str, now: Optional[float] = None) -> Optional[dict[str, Any]]:
    entry = cooldowns().get(alias)
    if isinstance(entry, dict) and float(entry.get("until") or 0) > (now or time.time()):
        return entry
    return None


def cooldown(alias: str, until: float, reason: str, detail: str = "") -> None:
    state = _state()
    block = state.get("cooldowns") if isinstance(state.get("cooldowns"), dict) else {}
    block[alias] = {"until": float(until), "reason": reason, "detail": detail[:300], "at": time.time()}
    state["cooldowns"] = block
    _write(_state_path(), state)


def clear(alias: str = "") -> None:
    state = _state()
    block = state.get("cooldowns") if isinstance(state.get("cooldowns"), dict) else {}
    if alias:
        block.pop(alias, None)
    else:
        block = {}
    state["cooldowns"] = block
    _write(_state_path(), state)


def note_usage(alias: str, snapshot: Any) -> None:
    """Remember an alias's latest rate-limit reading (for status displays)."""
    if not alias or not isinstance(snapshot, dict):
        return
    limits = snapshot.get("rateLimits") if isinstance(snapshot.get("rateLimits"), dict) else snapshot
    windows = [w for w in (limits.get("primary"), limits.get("secondary")) if isinstance(w, dict)]
    if not windows:
        return
    top = max(windows, key=lambda w: float(w.get("usedPercent") or 0))
    state = _state()
    block = state.get("usage") if isinstance(state.get("usage"), dict) else {}
    block[alias] = {"used_pct": float(top.get("usedPercent") or 0),
                    "window_mins": top.get("windowDurationMins"),
                    "resets_at": float(top.get("resetsAt") or 0), "at": time.time()}
    state["usage"] = block
    _write(_state_path(), state)


def usage(alias: str) -> dict[str, Any]:
    block = _state().get("usage")
    entry = block.get(alias) if isinstance(block, dict) else None
    return entry if isinstance(entry, dict) else {}


def blocked_until(alias: str, now: Optional[float] = None) -> float:
    """Epoch this alias is blocked until, or 0.0 when it is usable.

    Combines an explicit cooldown with a recorded usage reading still at 100%,
    so an account ``freeda codex check`` marked exhausted is not picked again
    even when no cooldown was written for it. A reading whose ``resets_at`` has
    passed never blocks: the window rolled over.
    """
    now = time.time() if now is None else now
    until = 0.0
    entry = cooldowns().get(alias)
    if isinstance(entry, dict):
        until = float(entry.get("until") or 0)
    reading = usage(alias)
    if reading:
        try:
            if float(reading.get("used_pct") or 0) >= 100.0:
                until = max(until, float(reading.get("resets_at") or 0))
        except (TypeError, ValueError):
            pass
    return until if until > now else 0.0


def pick(exclude: tuple[str, ...] = ()) -> Optional[str]:
    """First alias in the chain that is neither cooling down nor used up."""
    now = time.time()
    for alias in chain():
        if alias not in exclude and not blocked_until(alias, now):
            return alias
    return None


def next_ready() -> tuple[str, float]:
    """(alias, epoch) of the chain alias whose block ends first."""
    best = ("", 0.0)
    for alias in chain():
        until = blocked_until(alias)
        if until and (not best[1] or until < best[1]):
            best = (alias, until)
    return best


def reset_epoch(alias: str, now: Optional[float] = None) -> float:
    """The epoch when this alias's current quota window resets.

    Returns the earliest upcoming reset: either the cooldown `until` (if
    cooling down) or the `resets_at` from the latest usage reading. If neither
    is set or both are in the past, returns 0.0.
    """
    now = time.time() if now is None else now
    # If cooling down, the cooldown end is the effective reset.
    entry = cooldowns().get(alias)
    if isinstance(entry, dict):
        until = float(entry.get("until") or 0)
        if until > now:
            return until
    # Otherwise use the recorded usage reading's resets_at.
    reading = usage(alias)
    if reading:
        try:
            resets_at = float(reading.get("resets_at") or 0)
            if resets_at > now:
                return resets_at
        except (TypeError, ValueError):
            pass
    return 0.0


# -- quota / error classification ---------------------------------------------
def exhausted(snapshot: Any) -> Optional[float]:
    """Epoch when an exhausted rate-limit snapshot resets, or None if usable.

    Accepts ``account/rateLimits/read`` results and
    ``account/rateLimits/updated`` params.
    """
    if not isinstance(snapshot, dict):
        return None
    limits = snapshot.get("rateLimits") if isinstance(snapshot.get("rateLimits"), dict) else snapshot
    windows = [w for w in (limits.get("primary"), limits.get("secondary")) if isinstance(w, dict)]
    full = [w for w in windows if float(w.get("usedPercent") or 0) >= 100]
    credits = limits.get("credits") if isinstance(limits.get("credits"), dict) else {}
    has_credits = bool(credits.get("unlimited") or credits.get("hasCredits"))
    blocked = (snapshot.get("ordinaryUsageAllowed") is False and not has_credits) \
        or bool(limits.get("rateLimitReachedType")) or (full and not has_credits)
    if not blocked:
        return None
    resets = [float(w.get("resetsAt") or 0) for w in (full or windows) if w.get("resetsAt")]
    return max(resets) if resets else time.time() + QUOTA_FALLBACK


def classify(info: Any, message: str = "") -> str:
    """quota | rate | auth | "" for a Codex ``codexErrorInfo`` + message."""
    key = info if isinstance(info, str) else next(iter(info), "") if isinstance(info, dict) else ""
    text = message.lower()
    if key == "usageLimitExceeded" or "usage limit" in text or "quota" in text:
        return QUOTA
    if key == "unauthorized" or "401" in text or "refresh token" in text or "log in again" in text \
            or "authentication required" in text:
        return AUTH
    if key == "rateLimitExceeded" or "rate limit" in text:
        return RATE
    return ""


def penalty(kind: str, resets_at: Optional[float] = None) -> float:
    now = time.time()
    if kind == QUOTA:
        return resets_at if resets_at and resets_at > now else now + QUOTA_FALLBACK
    return now + (AUTH_COOLDOWN if kind == AUTH else RATE_COOLDOWN)


# -- per-alias CODEX_HOME ------------------------------------------------------
def _last_refresh(path: Path) -> str:
    return str(_read(path).get("last_refresh") or "")


def _copy_private(src: Path, dst: Path) -> None:
    fd, tmp = tempfile.mkstemp(dir=dst.parent, prefix=f".{dst.name}.")
    os.close(fd)
    shutil.copyfile(src, tmp)
    os.chmod(tmp, 0o600)
    os.replace(tmp, dst)


def _is_auth(name: str) -> bool:
    return name == "auth.lock" or name.startswith("auth.json")


def home_for(alias: str) -> Optional[str]:
    """CODEX_HOME for ``alias``; None means the default ``~/.codex``."""
    if not alias or alias == desktop_alias():
        return None
    return str(prepare(alias))


def prepare(alias: str) -> Path:
    """Build or refresh ``~/.freeda/codex-homes/<alias>``."""
    snap = switch_root() / alias / "auth.json"
    if not snap.is_file():
        raise RuntimeError(f"codex-accounts alias '{alias}' has no auth.json")
    home = homes_root() / alias
    home.mkdir(parents=True, exist_ok=True)
    os.chmod(home, 0o700)
    auth = home / "auth.json"
    if not auth.is_file() or _last_refresh(snap) > _last_refresh(auth):
        _copy_private(snap, auth)
    shared = codex_home()
    try:
        entries = list(shared.iterdir())
    except OSError:
        entries = []
    for src in entries:
        if _is_auth(src.name):
            continue
        dst = home / src.name
        if not dst.exists() and not dst.is_symlink():
            os.symlink(src, dst)
    for dst in home.iterdir():
        if dst.is_symlink() and not dst.exists():
            dst.unlink()
    return home


def save_back(alias: str) -> bool:
    """Copy a token refreshed in the alias home back into its snapshot."""
    if not alias:
        return False
    auth = homes_root() / alias / "auth.json"
    snap = switch_root() / alias / "auth.json"
    if not auth.is_file() or not snap.parent.is_dir():
        return False
    if _last_refresh(auth) <= _last_refresh(snap):
        return False
    try:
        if auth.read_bytes() == snap.read_bytes():
            return False
        _copy_private(auth, snap)
        return True
    except OSError:
        return False


def summary() -> list[dict[str, Any]]:
    """Chain with each alias's cooldown, for status displays."""
    current = desktop_alias()
    out = []
    for alias in chain():
        entry = cooling(alias)
        out.append({"alias": alias, "desktop": alias == current,
                    "cooling_until": float(entry["until"]) if entry else 0.0,
                    "reason": str(entry.get("reason") or "") if entry else "",
                    "usage": usage(alias)})
    return out


def probe(alias: str, binary: str, timeout: float = 45.0) -> dict[str, Any]:
    """Start a throwaway app-server on ``alias`` and read its quota.

    Refreshes the token as a side effect (saved back to the snapshot) and
    records or clears the alias's quota cooldown. Returns
    ``{"alias", "email", "plan", "limits", "resets_at", "error"}``.
    """
    import select
    import subprocess

    out: dict[str, Any] = {"alias": alias, "email": "", "plan": "", "limits": None,
                           "resets_at": None, "error": ""}
    home = home_for(alias)
    env = dict(os.environ, CODEX_HOME=home) if home else None
    proc = subprocess.Popen([binary, "app-server"], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                            stderr=subprocess.DEVNULL, text=True, env=env)
    try:
        def call(rid: int, method: str, params: dict) -> dict:
            assert proc.stdin and proc.stdout
            proc.stdin.write(json.dumps({"id": rid, "method": method, "params": params}) + "\n")
            proc.stdin.flush()
            end = time.time() + timeout
            while time.time() < end:
                ready, _, _ = select.select([proc.stdout], [], [], 1)
                if not ready:
                    continue
                line = proc.stdout.readline()
                if not line:
                    raise RuntimeError("codex app-server exited")
                msg = json.loads(line)
                if msg.get("id") == rid and "method" not in msg:
                    if msg.get("error"):
                        raise RuntimeError(str((msg["error"] or {}).get("message") or msg["error"]))
                    return msg.get("result") or {}
            raise RuntimeError(f"{method} timed out")

        call(1, "initialize", {"clientInfo": {"name": "freeda", "title": "Freeda", "version": "1"}})
        assert proc.stdin
        proc.stdin.write(json.dumps({"method": "initialized"}) + "\n")
        proc.stdin.flush()
        account = (call(2, "account/read", {"refreshToken": True}).get("account") or {})
        out["email"], out["plan"] = str(account.get("email") or ""), str(account.get("planType") or "")
        out["limits"] = call(3, "account/rateLimits/read", {})
        out["resets_at"] = exhausted(out["limits"])
        note_usage(alias, out["limits"])
    except Exception as exc:  # noqa: BLE001 - reported to the caller
        out["error"] = str(exc)
    finally:
        try:
            proc.terminate()
            proc.wait(5)
        except Exception:  # noqa: BLE001
            proc.kill()
        if home:
            save_back(alias)
    if out["resets_at"]:
        cooldown(alias, out["resets_at"], QUOTA, "out of quota (check)")
    elif out["error"]:
        kind = classify("", out["error"])
        if kind:
            cooldown(alias, penalty(kind), kind, out["error"])
    elif cooling(alias):
        clear(alias)
    return out
