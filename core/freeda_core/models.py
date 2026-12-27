"""The model registry: what each model is, and which model serves each role.

Phases before this one picked a model by naming a brain (`base`, `think`,
`code`) or a whole tier in config; the *metadata* a caller needs -- how big the
window is, whether the endpoint is chat-completions or the Responses API,
whether it takes tools or images, what it costs, how fast it is -- was scattered
across :mod:`context_utils` (windows), :mod:`cost` (prices) and prose. This
module is one small place that answers all of it, and it names the **roles**
background and foreground work is routed through:

    main     the strongest general reader/planner
    fast     low-latency chat and voice turns
    deep     long reasoning or review where quality outranks cost
    utility  cheap background work: summarise, compact, extract
    vision   image and screenshot understanding
    code     the code-mode brain that edits this repository

A role does not hardcode a model. It resolves through :mod:`brains` -- the same
``freeda brain <role> ...`` chains the CLI already writes -- so a tier with no
block of its own still inherits its parent's chain, and setting one model moves
every role that inherits it. :func:`resolve` reports the *declared* primary;
:func:`pick` reports the first candidate that is actually **usable** (its
endpoint has an adapter, so a model that needs a not-yet-written Responses
adapter is skipped rather than silently mis-called).

Nothing here blocks or calls a model. Standard library only.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Callable, Iterable, Optional

# --------------------------------------------------------------------------- vocabulary

#: Chat-completions endpoint (what every client in the repo speaks today).
CHAT = "chat"
#: OpenAI Responses API endpoint. The registry knows it, but no adapter is wired
#: yet, so :func:`is_available` skips such a model instead of mis-calling it.
RESPONSES = "responses"

#: Endpoint kind -> whether an adapter for it exists in this build.
ENDPOINTS: dict[str, bool] = {CHAT: True, RESPONSES: False}

#: The policy slots a mode or a background job can name. The middle five mirror
#: ``brains.TIER_NAMES``; ``code`` is the core code-mode brain.
ROLES: tuple[str, ...] = ("main", "fast", "deep", "utility", "vision", "code")

#: Why each role exists, so an explain command and the docs agree.
ROLE_PURPOSE: dict[str, str] = {
    "main": "the strongest general reader and planner",
    "fast": "low-latency chat and voice turns",
    "deep": "long reasoning or review where quality outranks cost",
    "utility": "cheap background work: summarise, compact, extract",
    "vision": "image and screenshot understanding",
    "code": "the code-mode brain that edits this repository",
}

#: Capabilities a caller may require of a role's model.
CAPABILITIES: tuple[str, ...] = ("tools", "vision")

#: Window assumed when neither the registry nor ``context_utils`` knows a model.
#: Deliberately small, so an unknown model compacts early rather than overflow.
DEFAULT_WINDOW = 8_192


@dataclass(frozen=True)
class Model:
    """One model's static facts.

    ``cost_in``/``cost_out`` are USD per **million** tokens and ``speed`` is a
    rough tokens/second; both are informational (``0`` means free *or* unknown --
    the budget table in config stays authoritative for gating). ``window`` of
    ``0`` means "ask :mod:`context_utils`", which is the single source of truth
    for the models it lists.
    """

    id: str
    provider: str
    endpoint: str = CHAT
    tools: bool = True
    vision: bool = False
    cost_in: float = 0.0
    cost_out: float = 0.0
    speed: float = 0.0
    window: int = 0
    available: bool = True
    note: str = ""

    @property
    def key(self) -> str:
        return f"{self.provider}/{self.id}"


def _m(model_id: str, provider: str, **kw: Any) -> Model:
    return Model(id=model_id, provider=provider, **kw)


# --------------------------------------------------------------------------- catalog

#: The curated catalog. Small on purpose: it holds the models Freeda actually
#: routes to (plus the Luna family, whose Responses path is still to be written)
#: rather than a mirror of every provider's ``/models`` list. A model that is not
#: here is still usable -- :func:`lookup` returns ``None`` and the caller falls
#: back to a conservative window -- this only records what we know for sure.
MODELS: tuple[Model, ...] = (
    # --- Token Harbor (free tier; the default cloud brain) -----------------
    _m("deepseek-v4.1-flash:free", "tokenharbor", window=1_048_576, speed=0.0,
       note="free tier; the default cloud brain"),
    _m("deepseek-v4-flash:free", "tokenharbor", window=1_000_000, speed=0.0),
    _m("mimo-v2.6-flash:free", "tokenharbor", window=128_000, speed=0.0),
    _m("mimo-v2.5:free", "tokenharbor", window=128_000, speed=0.0),
    # The Luna family needs the Responses API, which this build has not written
    # yet; registered (endpoint=responses, available=False) so a role pointed at
    # one degrades to the next candidate instead of being mis-called over chat.
    _m("gpt-6-luna", "tokenharbor", endpoint=RESPONSES, available=False,
       vision=True, note="Responses API adapter pending"),
    _m("gpt-6-luna-fast", "tokenharbor", endpoint=RESPONSES, available=False,
       vision=True, note="Responses API adapter pending"),
    _m("gpt-5.6-luna", "tokenharbor", endpoint=RESPONSES, available=False,
       vision=True, note="Responses API adapter pending"),
    _m("gpt-5.6-luna-fast", "tokenharbor", endpoint=RESPONSES, available=False,
       vision=True, note="Responses API adapter pending"),
    # --- OpenRouter (free tier) -------------------------------------------
    _m("nvidia/nemotron-3.5-lightning:free", "openrouter", window=1_048_576),
    _m("nvidia/nemotron-3.5-super-vl:free", "openrouter", window=1_048_576,
       vision=True),
    _m("nvidia/nemotron-3.5-super-vl-120b-a12b:free", "openrouter",
       window=1_048_576, vision=True),
    _m("inclusionai/ling-3.2-flash:free", "openrouter", window=128_000),
    # --- Local (no window limit beyond the server's KV fit) ---------------
    _m("qwen3.5-9b-mlx-4bit", "mlx", window=32_768, speed=0.0,
       note="local MLX; free"),
    _m("qwen/qwen3.5-9b", "lmstudio", window=32_768, note="local; free"),
    # --- Code-mode backends (windows arrive live; these are fallbacks) ----
    _m("auto", "copilot", window=128_000),
    _m("default", "codex", window=258_400),
    _m("beam-free", "opencode", window=128_000),
    _m("deepseek-v4.1-flash-free", "opencode", window=128_000),
)

_BY_KEY: dict[str, Model] = {}
for _entry in MODELS:
    _BY_KEY.setdefault(_entry.key, _entry)   # "provider/model"
    _BY_KEY.setdefault(_entry.id, _entry)    # model id alone, first wins


# --------------------------------------------------------------------------- lookup

def lookup(provider: str, model: str) -> Optional[Model]:
    """The catalog entry for a provider/model pair, or ``None``."""
    p = str(provider or "").strip()
    mid = str(model or "").strip()
    if not mid:
        return None
    return _BY_KEY.get(f"{p}/{mid}") or _BY_KEY.get(mid)


def endpoint(provider: str, model: str) -> str:
    """The endpoint kind for a pair; ``chat`` when unknown."""
    meta = lookup(provider, model)
    return meta.endpoint if meta is not None else CHAT


def is_available(meta: Optional[Model]) -> bool:
    """Whether a model can actually be called in this build.

    An unregistered model is assumed callable over chat -- the conservative,
    backwards-compatible answer -- while a registered one needs both its own
    ``available`` flag and a wired adapter for its endpoint.
    """
    if meta is None:
        return True
    return bool(meta.available) and bool(ENDPOINTS.get(meta.endpoint, False))


def supports(provider: str, model: str, capability: str) -> bool:
    """Whether a pair supports ``"tools"`` or ``"vision"``.

    Unknown models are assumed to take tools but not images, so a caller that
    needs vision will not pick an unverified model by accident.
    """
    meta = lookup(provider, model)
    if meta is None:
        return capability == "tools"
    return bool(getattr(meta, capability, False))


def window(provider: str, model: str) -> int:
    """The context window (tokens) for a pair, conservatively.

    The registry's own value wins when it has one; otherwise defer to
    :mod:`context_utils`, which owns the authoritative table, and fall back to
    :data:`DEFAULT_WINDOW`.
    """
    meta = lookup(provider, model)
    if meta is not None and meta.window > 0:
        return int(meta.window)
    try:
        from freeda_app.runtime import context_utils

        if context_utils.is_known_model(provider, model):
            return int(context_utils.get_context_window(provider, model))
        return int(context_utils.DEFAULT_CONTEXT)
    except Exception:  # noqa: BLE001 - sizing must never be fatal
        return DEFAULT_WINDOW


# --------------------------------------------------------------------------- roles

@dataclass(frozen=True)
class Resolved:
    """The model a role resolves to, and how confident we are in it."""

    role: str
    provider: str
    model: str
    meta: Optional[Model] = None
    inherited: bool = False
    usable: bool = True

    @property
    def key(self) -> str:
        return f"{self.provider}/{self.model}" if self.model else ""

    @property
    def window(self) -> int:
        return window(self.provider, self.model) if self.model else 0

    @property
    def endpoint(self) -> str:
        return endpoint(self.provider, self.model)


def _validate(role: str) -> str:
    name = str(role or "").strip() or "main"
    if name not in ROLES and name not in ("base", "think", "terminal"):
        raise ValueError(f"unknown role {role!r}; choose from {ROLES}")
    return name


def _candidates(role: str) -> list[Any]:
    """The brain chain for a role, falling back to the base brain.

    Tiers already inherit a parent chain inside :mod:`brains`; the extra base
    fallback only matters for a role whose own chain is empty (for example a
    ``code`` brain that was never configured), so a summariser still has a model.
    """
    from freeda_app.runtime import brains

    candidates = brains.chain(role)
    if not candidates and role != "base":
        candidates = brains.chain("base")
    return candidates


def _inherited(role: str) -> bool:
    try:
        from freeda_app.runtime import brains

        return brains.inherited_from(role) is not None
    except Exception:  # noqa: BLE001 - provenance is cosmetic
        return False


def resolve(role: str) -> Resolved:
    """The *declared* primary for a role (its chain head), usable or not."""
    name = _validate(role)
    candidates = _candidates(name)
    if not candidates:
        return Resolved(name, "", "", None, _inherited(name), usable=False)
    head = candidates[0]
    meta = lookup(head.provider, head.model)
    return Resolved(name, str(head.provider), str(head.model), meta,
                    _inherited(name), usable=is_available(meta))


def pick(role: str, *, require: Iterable[str] = ()) -> Optional[Resolved]:
    """The first candidate for a role that is actually usable right now.

    ``require`` names capabilities the model must support (``"tools"`` or
    ``"vision"``). Returns ``None`` when no candidate qualifies, so a caller can
    fall back rather than call an unwired endpoint.
    """
    name = _validate(role)
    needs = tuple(require)
    for cand in _candidates(name):
        provider, model = str(cand.provider), str(cand.model)
        meta = lookup(provider, model)
        if not is_available(meta):
            continue
        if any(not supports(provider, model, cap) for cap in needs):
            continue
        return Resolved(name, provider, model, meta, _inherited(name), usable=True)
    return None


def role_model(role: str, *, require: Iterable[str] = ()) -> tuple[str, str]:
    """The ``(provider, model)`` a role will use: the usable pick, else the head.

    Returns ``("", "")`` for a role with no chain at all.
    """
    got = pick(role, require=require) or resolve(role)
    return got.provider, got.model


def role_window(role: str) -> int:
    """The context window a role will run against."""
    provider, model = role_model(role)
    return window(provider, model) if model else 0


def describe(role: str) -> dict[str, Any]:
    """A plain dict for an explain command: declared, picked and why."""
    name = _validate(role)
    declared = resolve(name)
    picked = pick(name)
    meta = declared.meta
    return {
        "role": name,
        "purpose": ROLE_PURPOSE.get(name, ""),
        "provider": declared.provider,
        "model": declared.model,
        "inherited": declared.inherited,
        "endpoint": declared.endpoint,
        "window": declared.window,
        "tools": supports(declared.provider, declared.model, "tools") if declared.model else False,
        "vision": supports(declared.provider, declared.model, "vision") if declared.model else False,
        "cost_in": getattr(meta, "cost_in", 0.0),
        "cost_out": getattr(meta, "cost_out", 0.0),
        "speed": getattr(meta, "speed", 0.0),
        "available": is_available(meta),
        "usable": picked is not None,
        "picked": picked.key if picked is not None else "",
        "note": getattr(meta, "note", "") if meta is not None else "",
    }


def all_roles() -> dict[str, dict[str, Any]]:
    """Every role described, in :data:`ROLES` order."""
    return {name: describe(name) for name in ROLES}


# --------------------------------------------------------------------------- consumers

def utility_summariser() -> Optional[Callable[[str], str]]:
    """A summariser that routes text to the ``utility`` role, or ``None``.

    The one place the compaction and snapshot paths agree on which model does
    cheap background work. Returns ``None`` -- so the caller keeps its
    deterministic digest -- when no utility model is reachable or the client
    cannot summarise.
    """
    got = pick("utility")
    if got is None or not got.model:
        return None
    try:
        from freeda_app.runtime import assistant

        client = getattr(getattr(assistant, "Z", None), "c", None)
    except Exception:  # noqa: BLE001 - no client means no model summary
        return None
    if client is None or not hasattr(client, "summarize_segment"):
        return None
    model = got.model

    def summariser(text: str) -> str:
        return client.summarize_segment(text, model=model)

    return summariser
