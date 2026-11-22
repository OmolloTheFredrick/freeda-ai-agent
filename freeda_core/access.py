"""Principals and access configuration (Phase 1).

A :class:`Principal` is *who is asking*. :func:`resolve_principal` turns a
surface plus credentials into a Principal, or rejects the request. The current
principal rides a :class:`contextvars.ContextVar` so tools can read it; because
the agent runs on a separate event-loop thread, it is set **inside** the turn
coroutine and bound explicitly for ``run_in_executor`` work.

With no ``config/access.toml`` the resolver runs in documented owner-only
compatibility mode: local surfaces are the owner and only the owner is allowed.

Standard library only.
"""
from __future__ import annotations

import contextvars
import tomllib
from collections.abc import Callable, Iterator, Mapping
from contextlib import contextmanager
from dataclasses import dataclass, replace
from pathlib import Path
from typing import Any

from . import paths

LOCAL_SURFACES = ("desktop", "terminal", "workspace", "orb", "mini")
TOKEN_SURFACES = ("phone", "tv")
VALID_SURFACES = LOCAL_SURFACES + TOKEN_SURFACES + ("telegram", "cron")

_SOURCE_TO_SURFACE = {
    "orb": "orb", "mini": "mini", "workspace": "workspace",
    "mobile": "phone", "phone": "phone", "tv": "tv", "telegram": "telegram",
}


class NoPrincipal(RuntimeError):
    """The current principal is required but unset (fail closed)."""


class AccessConfigError(ValueError):
    """``config/access.toml`` is present but invalid; refuse to start."""


@dataclass(frozen=True)
class Principal:
    id: str
    name: str
    kind: str          # human | bot | service | agent
    role: str          # key into roles
    surface: str       # desktop | terminal | workspace | orb | mini | phone | tv | telegram | cron
    auth: str = "none"  # local | token | tailnet | telegram | none
    device_id: str | None = None
    parent: str | None = None


OWNER_LOCAL = Principal(
    id="owner", name="Owner", kind="human", role="owner",
    surface="desktop", auth="local",
)


_current: contextvars.ContextVar[Principal | None] = contextvars.ContextVar(
    "freeda_principal", default=None,
)


def current() -> Principal:
    """The current principal, or raise :class:`NoPrincipal` (fail closed)."""
    p = _current.get()
    if p is None:
        raise NoPrincipal("no principal is set for this turn")
    return p


def effective() -> Principal:
    """The current principal, falling back to :data:`OWNER_LOCAL` when unset.

    Use where a value is needed but the caller is a trusted local path that
    predates principals; prefer :func:`current` in new code.
    """
    return _current.get() or OWNER_LOCAL


@contextmanager
def use(p: Principal) -> Iterator[Principal]:
    """Set the current principal for the duration of the block."""
    token = _current.set(p)
    try:
        yield p
    finally:
        _current.reset(token)


def bind(fn: Callable[..., Any]) -> Callable[..., Any]:
    """Wrap ``fn`` so it runs with the caller's principal context.

    Passing ``access.bind(tool_fn)`` to ``run_in_executor`` carries the
    ContextVar across the thread boundary, which a bare call would lose.
    """
    ctx = contextvars.copy_context()

    def wrapped(*args: Any, **kwargs: Any) -> Any:
        return ctx.run(fn, *args, **kwargs)

    return wrapped


def principal_key(principal: Principal | None) -> str:
    """A stable key for one principal's own state (transcripts, live turns).

    ``"owner"`` for the owner, local surfaces, and an unset principal, so the
    owner keeps the single shared bucket they always had. A resolved non-owner
    principal (today, a Telegram family or partner) gets its own key -- their
    transcript, live turn and scratch state stay isolated from everyone else's.
    """
    if principal is None:
        return "owner"
    if str(getattr(principal, "auth", "local") or "local") == "local":
        return "owner"
    if str(getattr(principal, "role", "") or "") == "owner":
        return "owner"
    return str(getattr(principal, "id", "") or "") or "owner"


def surface_for_source(source: str) -> str:
    """Map Freeda's turn ``source`` to an access surface."""
    return _SOURCE_TO_SURFACE.get(str(source or "").strip().lower(), "desktop")


# --------------------------------------------------------------------------- config

@dataclass(frozen=True)
class Role:
    name: str
    modes: tuple[str, ...]
    allow: tuple[str, ...]
    deny: tuple[str, ...]
    memory_scopes: tuple[str, ...] = ("all",)
    approvals: str = "none"


@dataclass(frozen=True)
class AccessConfig:
    groups: dict[str, tuple[str, ...]]
    roles: dict[str, Role]
    principals: dict[str, Principal]
    principal_surfaces: dict[str, tuple[str, ...]]
    telegram_map: dict[str, str]
    path: Path


_TOP_KEYS = {"version", "groups", "roles", "principals", "surfaces"}
_ROLE_KEYS = {"modes", "allow", "deny", "memory_scopes", "approvals"}
_PRINCIPAL_KEYS = {"id", "name", "role", "kind", "surfaces", "auth", "device_id", "parent"}

_CACHE: dict[str, tuple[int, int, AccessConfig | None]] = {}


def config_path() -> Path:
    return paths.home() / "config" / "access.toml"


def clear_cache() -> None:
    """Forget cached configs (tests call this after rewriting the file)."""
    _CACHE.clear()


def load_config(path: Path | None = None) -> AccessConfig | None:
    """Load ``config/access.toml``, or ``None`` when it does not exist.

    Cached by path + (mtime, size); raises :class:`AccessConfigError` on a bad
    file rather than guessing.
    """
    p = Path(path) if path is not None else config_path()
    key = str(p)
    try:
        st = p.stat()
    except OSError:
        _CACHE.pop(key, None)
        return None
    hit = _CACHE.get(key)
    if hit and hit[0] == st.st_mtime_ns and hit[1] == st.st_size:
        return hit[2]
    cfg = _parse(tomllib.loads(p.read_text(encoding="utf-8")), p)
    _CACHE[key] = (st.st_mtime_ns, st.st_size, cfg)
    return cfg


def _as_str_list(value: Any, where: str) -> tuple[str, ...]:
    if value is None:
        return ()
    if not isinstance(value, list) or not all(isinstance(x, str) for x in value):
        raise AccessConfigError(f"{where} must be a list of strings")
    return tuple(value)


def _check_group_refs(patterns: tuple[str, ...], groups: Mapping[str, tuple[str, ...]],
                      where: str) -> None:
    for pat in patterns:
        if pat.startswith("@") and pat[1:] not in groups:
            raise AccessConfigError(f"{where}: unknown group {pat!r}")


def _parse(data: dict, path: Path) -> AccessConfig:
    unknown = set(data) - _TOP_KEYS
    if unknown:
        raise AccessConfigError(f"{path.name}: unknown keys {sorted(unknown)}")
    if data.get("version") != 1:
        raise AccessConfigError(f"{path.name}: version must be 1")

    groups: dict[str, tuple[str, ...]] = {}
    for name, pats in (data.get("groups") or {}).items():
        groups[name] = _as_str_list(pats, f"group {name!r}")

    roles: dict[str, Role] = {}
    for name, raw in (data.get("roles") or {}).items():
        if not isinstance(raw, dict):
            raise AccessConfigError(f"role {name!r} must be a table")
        extra = set(raw) - _ROLE_KEYS
        if extra:
            raise AccessConfigError(f"role {name!r}: unknown keys {sorted(extra)}")
        allow = _as_str_list(raw.get("allow"), f"role {name}.allow")
        deny = _as_str_list(raw.get("deny"), f"role {name}.deny")
        _check_group_refs(allow, groups, f"role {name}.allow")
        _check_group_refs(deny, groups, f"role {name}.deny")
        roles[name] = Role(
            name=name,
            modes=_as_str_list(raw.get("modes"), f"role {name}.modes"),
            allow=allow,
            deny=deny,
            memory_scopes=_as_str_list(raw.get("memory_scopes"), f"role {name}.memory_scopes") or ("all",),
            approvals=str(raw.get("approvals") or "none"),
        )

    principals: dict[str, Principal] = {}
    principal_surfaces: dict[str, tuple[str, ...]] = {}
    for raw in (data.get("principals") or []):
        if not isinstance(raw, dict):
            raise AccessConfigError("each principal must be a table")
        extra = set(raw) - _PRINCIPAL_KEYS
        if extra:
            raise AccessConfigError(f"principal: unknown keys {sorted(extra)}")
        pid = raw.get("id")
        if not isinstance(pid, str) or not pid:
            raise AccessConfigError("a principal needs a non-empty string id")
        if pid in principals:
            raise AccessConfigError(f"duplicate principal id {pid!r}")
        role = raw.get("role")
        if role not in roles:
            raise AccessConfigError(f"principal {pid!r}: unknown role {role!r}")
        surfaces = _as_str_list(raw.get("surfaces"), f"principal {pid}.surfaces")
        for s in surfaces:
            if s not in VALID_SURFACES:
                raise AccessConfigError(f"principal {pid!r}: unknown surface {s!r}")
        principals[pid] = Principal(
            id=pid,
            name=str(raw.get("name") or pid),
            kind=str(raw.get("kind") or "human"),
            role=str(role),
            surface=surfaces[0] if surfaces else "desktop",
            auth=str(raw.get("auth") or "none"),
            device_id=raw.get("device_id") or None,
            parent=raw.get("parent") or None,
        )
        principal_surfaces[pid] = surfaces

    telegram_map: dict[str, str] = {}
    for sname, sraw in (data.get("surfaces") or {}).items():
        if sname not in VALID_SURFACES:
            raise AccessConfigError(f"unknown surface table {sname!r}")
        if not isinstance(sraw, dict):
            raise AccessConfigError(f"surface {sname!r} must be a table")
        extra = set(sraw) - {"map"}
        if extra:
            raise AccessConfigError(f"surface {sname!r}: unknown keys {sorted(extra)}")
        mapping = sraw.get("map") or {}
        if not isinstance(mapping, dict):
            raise AccessConfigError(f"surface {sname!r}.map must be a table")
        for k, v in mapping.items():
            if v not in principals:
                raise AccessConfigError(f"surface {sname!r}: map value {v!r} is not a principal")
        if sname == "telegram":
            telegram_map = {str(k): str(v) for k, v in mapping.items()}

    return AccessConfig(groups=groups, roles=roles, principals=principals,
                        principal_surfaces=principal_surfaces,
                        telegram_map=telegram_map, path=path)


# --------------------------------------------------------------------------- resolve

def _with(p: Principal, surface: str, auth: str) -> Principal:
    return replace(p, surface=surface, auth=auth)


def _principal_for(cfg: AccessConfig, pid: str, surface: str, auth: str) -> Principal:
    base = cfg.principals.get(pid)
    if base is None:
        raise PermissionError(f"unknown principal {pid!r}")
    if surface not in cfg.principal_surfaces.get(pid, ()):
        raise PermissionError(f"principal {pid!r} may not use surface {surface!r}")
    return _with(base, surface, auth)


def _local_owner(cfg: AccessConfig, surface: str, auth: str) -> Principal:
    for pid in ("owner", *cfg.principals):
        base = cfg.principals.get(pid)
        if base and base.role == "owner" and surface in cfg.principal_surfaces.get(pid, ()):
            return _with(base, surface, auth)
    for pid, base in cfg.principals.items():
        if surface in cfg.principal_surfaces.get(pid, ()):
            return _with(base, surface, auth)
    raise PermissionError(f"no principal may use surface {surface!r}")


def resolve_principal(
    surface: str,
    credentials: Mapping[str, Any] | None = None,
    *,
    config: AccessConfig | None = None,
) -> Principal:
    """Return the Principal for a surface, or raise ``PermissionError``.

    ``config=None`` means owner-only compatibility mode (no ``access.toml``);
    pass the loaded config explicitly, or omit it to load from disk.
    """
    if surface not in VALID_SURFACES:
        raise PermissionError(f"unknown surface {surface!r}")
    cfg = load_config() if config is None else config

    if surface in LOCAL_SURFACES:
        if cfg is None:
            return _with(OWNER_LOCAL, surface, "local")
        return _local_owner(cfg, surface, "local")

    if surface in TOKEN_SURFACES:
        # Shared token maps to the owner until Phase 9 device pairing exists.
        if cfg is None:
            return _with(OWNER_LOCAL, surface, "token")
        return _local_owner(cfg, surface, "token")

    if surface == "telegram":
        creds = dict(credentials or {})
        uid = str(creds.get("user_id") or creds.get("from_id") or "")
        if cfg is None:
            # Compatibility: the bridge already gated with its allow-list.
            return _with(OWNER_LOCAL, "telegram", "telegram")
        pid = cfg.telegram_map.get(uid)
        if not pid:
            raise PermissionError(f"telegram user {uid!r} is not mapped to a principal")
        return _principal_for(cfg, pid, "telegram", "telegram")

    # cron / service surfaces need an explicit principal in config.
    if cfg is None:
        return _with(OWNER_LOCAL, surface, "local")
    raise PermissionError(f"surface {surface!r} requires an explicit principal")
