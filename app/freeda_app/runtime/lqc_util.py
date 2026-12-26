"""Local-qwen client utilities: brain/router loading, provider config and turn helpers.

Extracted from ``local_qwen_client``. Module state stays in the facade;
access goes through ``_facade()`` so test monkeypatching keeps working."""
from __future__ import annotations

import importlib
import json
import sys
import os
import re
import time
import traceback
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _load_brains() -> Any:
    """The workspace ``brains`` module, or None if it cannot be imported.

    Kept lazy and guarded: a missing/broken brains.py must never take the
    client down — callers fall back to the legacy pyclaw.json lookup.
    """
    try:
        from freeda_app.runtime import brains  # type: ignore

        return brains
    except Exception:  # noqa: BLE001
        return None


def _load_router() -> Any:
    """The workspace ``router`` module, or None if it cannot be imported.

    Guarded like ``_load_brains``: callers fall back to the plain
    ``context.brain_for_modes`` mapping, so a broken router never breaks a turn.
    """
    try:
        from freeda_app.runtime import router  # type: ignore

        return router
    except Exception:  # noqa: BLE001
        return None


def _load_cost() -> Any:
    """The workspace ``cost`` module, or None if it cannot be imported.

    Guarded: an absent/broken cost cap must never take a turn down — the
    caller simply skips the (opt-in) budget check.
    """
    try:
        from freeda_app.runtime import cost  # type: ignore

        return cost
    except Exception:  # noqa: BLE001
        return None


def _is_idle_stall(exc: BaseException) -> bool:
    """True for the OpenCode idle watchdog, not the overall code timeout."""
    return _facade().OPENCODE_IDLE_STALL in str(exc or "").lower()


def _account_free_cap(mod: Any, exc: BaseException) -> bool:
    """Whether ``brains`` calls this error an account-level free-tier cap.

    Guarded so a ``brains.py`` predating the check simply returns False and the
    turn keeps its old rotate-everything behaviour.
    """
    check = getattr(mod, "account_cap_reached", None)
    if not callable(check):
        return False
    try:
        return bool(check(exc))
    except Exception:  # noqa: BLE001 - classification never breaks a turn
        return False


def _known_dry(mod: Any, cand: Any) -> bool:
    """Whether ``brains`` already marks this candidate's key out of quota.

    A TokenHarbor key at 100% or an OpenRouter key whose free counter is spent
    cannot answer, so the turn should not spend a request finding that out.
    """
    try:
        return bool(mod.quota_blocked(cand))
    except Exception:  # noqa: BLE001 - metadata never blocks a turn
        return False


def _thinking_enabled() -> bool:
    """FREEDA_ENABLE_THINKING=0 keeps local Qwen from generating reasoning."""
    value = os.environ.get("FREEDA_ENABLE_THINKING", "0").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _usage_total(usage: Any) -> int:
    """Tokens in a usage block, accepting either naming convention."""
    if not isinstance(usage, dict):
        return 0
    if usage.get("total_tokens") is not None:
        return int(usage.get("total_tokens") or 0)
    return int(usage.get("input_tokens") or 0) + int(usage.get("output_tokens") or 0)


def _local_endpoint(base_url: Optional[str]) -> bool:
    url = (base_url or "").lower()
    return any(host in url for host in ("127.0.0.1", "localhost", "0.0.0.0", "[::1]"))


def _no_think_body(base_url: Optional[str]) -> dict[str, Any]:
    """Request-level switch understood by mlx-openai-server/Qwen templates."""
    if _facade()._thinking_enabled() or not _facade()._local_endpoint(base_url):
        return {}
    return {"chat_template_kwargs": {"enable_thinking": False}}


def _install_pyclaw_no_think() -> None:
    """Add the Qwen thinking switch to PyClaw's OpenAI-compatible stream.

    PyClaw's ModelConfig has no extra_body field, so wrapping its stream
    function is the least invasive way to cover the agent/tool routes too.
    """
    try:
        from pyclaw.agents import stream as ps
    except Exception:
        return
    if getattr(ps, "_freeda_no_think", False):
        return
    if not hasattr(ps, "_stream_openai") or not hasattr(ps, "_build_completion_event"):
        return

    async def _stream_openai_no_think(model, messages, tools=None):
        from openai import AsyncOpenAI

        ps.logger.debug(
            "OpenAI stream: model=%s base_url=%s",
            model.model_id,
            model.base_url or "default",
        )
        client = AsyncOpenAI(
            api_key=model.api_key or "not-set",
            base_url=model.base_url,
        )

        kwargs: dict[str, Any] = {
            "model": model.model_id,
            "messages": messages,
            "stream": True,
            # Ask for the trailing usage chunk. Without it every OpenAI-
            # compatible stream ends with no token counts, so the workspace
            # gauge and PyClaw's cost ledger would both stay empty.
            "stream_options": {"include_usage": True},
        }
        if model.max_tokens:
            kwargs["max_tokens"] = model.max_tokens
        if model.temperature is not None:
            kwargs["temperature"] = model.temperature
        if tools:
            kwargs["tools"] = tools
        extra = _facade()._no_think_body(model.base_url)
        if extra:
            kwargs["extra_body"] = extra

        tool_calls_acc: dict[int, dict[str, Any]] = {}
        current_text = ""
        usage_obj = None

        try:
            stream = await client.chat.completions.create(**kwargs)
        except Exception as exc:  # noqa: BLE001 - retry without stream_options
            # A few OpenAI-compatible servers reject stream_options outright.
            # Retry once without it rather than failing the whole turn.
            if kwargs.pop("stream_options", None):
                ps.logger.debug("retrying without stream_options: %s", exc)
                stream = await client.chat.completions.create(**kwargs)
            else:
                raise

        async for chunk in stream:
            # The final usage chunk carries empty choices; read it before the
            # guard below skips the chunk.
            if getattr(chunk, "usage", None):
                usage_obj = chunk.usage
            choice = chunk.choices[0] if chunk.choices else None
            if not choice:
                continue

            delta = choice.delta
            if delta and delta.content:
                current_text += delta.content
                yield ps.AgentEvent(type="message_update", delta=delta.content)

            if delta and delta.tool_calls:
                for tc_delta in delta.tool_calls:
                    idx = tc_delta.index
                    if idx not in tool_calls_acc:
                        tool_calls_acc[idx] = {
                            "id": tc_delta.id or "",
                            "name": "",
                            "arguments": "",
                        }
                    if tc_delta.id:
                        tool_calls_acc[idx]["id"] = tc_delta.id
                    if tc_delta.function:
                        if tc_delta.function.name:
                            tool_calls_acc[idx]["name"] = tc_delta.function.name
                        if tc_delta.function.arguments:
                            tool_calls_acc[idx]["arguments"] += tc_delta.function.arguments

        if usage_obj is not None:
            yield ps.AgentEvent(
                type="message_end",
                usage={
                    "input_tokens": getattr(usage_obj, "prompt_tokens", 0) or 0,
                    "output_tokens": getattr(usage_obj, "completion_tokens", 0) or 0,
                },
            )

        if tool_calls_acc or current_text:
            yield ps._build_completion_event(current_text, tool_calls_acc)

    ps._stream_openai = _stream_openai_no_think
    ps._freeda_no_think = True


def _model_note(label: str, model: str, brain: str = "") -> str:
    """The line that tells Freeda which model is answering this turn.

    Every path appends it, so "which model are you using?" is answered from
    the live route instead of whatever the weights remember about themselves.
    """
    where = f"{label} ({model})" if model and model != label else (model or label)
    brain_part = f" as Freeda's {brain} brain" if brain else ""
    return ("\n\nModel note for this turn (authoritative): you are running on "
            f"{where}{brain_part}. When asked which model, brain or provider "
            "you are using, answer with exactly this and never guess.")


def _principal_session_key(provider: str, principal) -> str:
    """The transcript key for a turn, or ``provider`` for the shared file.

    A resolved non-owner principal (today, a Telegram family/partner) gets its
    own transcript keyed ``<provider>@<id>`` so their history is isolated from
    everyone else's and cannot poison another person's turn. The owner, local
    turns and the phone keep the shared ``<provider>`` transcript.
    """
    key = _facade().access.principal_key(principal)
    return provider if key == "owner" else f"{provider}@{key}"


def _identity_block(principal) -> str:
    """A top-of-prompt line naming who this turn serves.

    Only emitted for a resolved, non-local principal (today, Telegram), so the
    owner at their own desk and the phone see no change. It is placed before the
    big tool prompt because a small model attends to the top first; the bridge's
    end-of-prompt note alone was being ignored when it answered from memory.
    """
    if principal is None:
        return ""
    if str(getattr(principal, "auth", "local") or "local") == "local":
        return ""
    name = str(getattr(principal, "name", "") or getattr(principal, "id", "") or "")
    if not name:
        return ""
    role = str(getattr(principal, "role", "") or "guest")
    surface_name = str(getattr(principal, "surface", "") or "").capitalize()
    where = f" on {surface_name}" if surface_name else ""
    template = _facade().IDENTITY_BLOCKS.get(role, _facade().IDENTITY_BLOCKS["other"])
    block = template.format_map({"name": name, "where": where, "role": role})
    # The owner's shared status ("going to bed") is visible only to the roles he
    # named; it rides here so a partner/family turn can answer "what's he doing?".
    try:
        from freeda_core import status as _status

        note = _status.block_for_role(role)
    except Exception:  # noqa: BLE001 - status must never break a prompt
        note = ""
    return block + note


def _pyclaw_config() -> dict[str, Any]:
    path = Path.home() / ".pyclaw" / "pyclaw.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise _facade().APIError(f"Could not read {path}: {exc}") from exc


def _active_provider_from_config() -> tuple[str, dict[str, Any], str]:
    cfg = _facade()._pyclaw_config()
    defaults = cfg.get("agents", {}).get("defaults", {})
    name = str(defaults.get("provider") or "lmstudio")
    model = str(defaults.get("model") or "")
    provider_cfg = cfg.get("models", {}).get("providers", {}).get(name, {}) or {}
    return name, provider_cfg, model


def _opencode_config_path() -> Path:
    """Locate OpenCode's ``opencode.json`` (honours OPENCODE_CONFIG_DIR)."""
    override = os.environ.get("OPENCODE_CONFIG_DIR")
    if override:
        return Path(override).expanduser() / "opencode.json"
    xdg = os.environ.get("XDG_CONFIG_HOME")
    base = Path(xdg).expanduser() if xdg else (Path.home() / ".config")
    return base / "opencode" / "opencode.json"


def _opencode_model_from_config() -> Optional[str]:
    """Read the ``model`` key from OpenCode's config, if present.

    This is the value ``freeda code-brain`` writes, so reading it live lets a
    running orb honour a model change without needing a restart.
    """
    path = _facade()._opencode_config_path()
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text())
    except (OSError, json.JSONDecodeError):
        return None
    if isinstance(data, dict) and data.get("model"):
        model = str(data["model"]).strip()
        return model or None
    return None


def _opencode_model_from_env_file() -> Optional[str]:
    """Read ``FREEDA_OPENCODE_MODEL`` from the project ``.env`` file.

    The ``.env`` file is the user's chosen source of truth for code mode, and
    reading it directly means it wins over a stale value exported in the shell
    (the orb is usually started from a shell whose env predates the change).
    """
    from freeda_app.paths import repo_root
    path = repo_root() / ".env"
    if not path.is_file():
        return None
    try:
        from dotenv import dotenv_values  # type: ignore

        value = dotenv_values(path).get("FREEDA_OPENCODE_MODEL")
    except Exception:
        value = None
    if value is None:
        # Fall back to a simple KEY=VALUE scan if python-dotenv is unavailable.
        try:
            for raw in path.read_text().splitlines():
                line = raw.strip()
                if line.startswith("#") or "=" not in line:
                    continue
                key, _, val = line.partition("=")
                if key.strip() == "FREEDA_OPENCODE_MODEL":
                    value = val.strip().strip('"').strip("'")
                    break
        except OSError:
            return None
    value = (value or "").strip()
    return value or None


def _tokenharbor_config() -> tuple[str, str, str]:
    cfg = _facade()._pyclaw_config()
    provider_cfg = cfg.get("models", {}).get("providers", {}).get("tokenharbor", {}) or {}
    base_url = (os.environ.get("TOKENHARBOR_BASE_URL")
                or provider_cfg.get("baseUrl")
                or _facade().TOKENHARBOR_URL).rstrip("/")
    api_key = os.environ.get("TOKENHARBOR_API_KEY") or provider_cfg.get("apiKey") or ""
    model = os.environ.get("TOKENHARBOR_MODEL") or provider_cfg.get("model") or _facade().TOKENHARBOR_MODEL
    if not api_key:
        raise _facade().APIError(
            "The route needs TokenHarbor, but ~/.pyclaw/pyclaw.json has no "
            "tokenharbor.apiKey. Add one, or switch to a mode that uses the "
            "active provider."
        )
    return base_url, api_key, model


def _code_native() -> bool:
    """Whether native code mode is on (Phase C2, ``FREEDA_CODE_NATIVE``)."""
    from freeda_core.coding_agents import code_native as _native

    return _native()


def _agent() -> Any:
    with _facade()._agent_lock:
        if _facade()._agent_module is None:
            from freeda_app.paths import repo_root
            path = Path(os.environ.get("FREEDA_AGENT_PATH") or (repo_root() / "app" / "freeda_app" / "cli" / "agent.py"))
            if not path.exists():
                raise _facade().APIError(f"agent.py not found at {path} (set FREEDA_AGENT_PATH to its location).")
            spec = importlib.util.spec_from_file_location("freeda_agent", path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["freeda_agent"] = module
            try:
                spec.loader.exec_module(module)
            except Exception as exc:
                sys.modules.pop("freeda_agent", None)
                raise _facade().APIError(f"could not import {path.name}: {type(exc).__name__}: {exc}") from exc
            _facade()._agent_module = module
        return _facade()._agent_module


def _is_reasoning_leak(text: str) -> bool:
    return text.lstrip().lower().startswith(("thinking process", "<think>", "</think>"))


def _code_label(label: str) -> str:
    from freeda_app.runtime import code_backend
    other = {"copilot": "Copilot", "codex": "Codex"}.get(code_backend.backend())
    if other:
        return label.replace("OpenCode", other) if "OpenCode" in label else f"{other} · code mode"
    return label

