"""Phone modes, state and prompt identity for the mobile bridge.

Extracted from ``mobile_bridge`` — the phone's own mode memory, wire
events, code-backend config and the system-prompt identity helpers."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _mb():
    """The mobile_bridge facade, lazily — module state and cross-leaf names
    resolve through it, so monkeypatching the facade keeps working."""
    import sys as _sys
    return _sys.modules.get("freeda_app.bridges.mobile_bridge") or _sys.modules.get("mobile_bridge") or __import__("freeda_app.bridges.mobile_bridge", fromlist=["x"])

# ---------------------------------------------------------------------------
# The phone keeps its own mode (independent of the desktop's toggles) but uses
# the same configs: brains, code backend, project folder and conversation. Its
# chat transcript is the desktop's, so the two devices share one conversation.
try:
    client = _mb().LocalLMClient()
    client.share_role = "follow"
    _mb().assistant.configure(client=client, orb_window=lambda: None)
    _mb().log("Assistant configured successfully.")
except Exception as e:
    _mb().log(f"Failed to initialize LocalLMClient: {e}")
    client = None

MODE_FILE = Path(os.environ.get("FREEDA_MOBILE_MODE_FILE")
                 or (Path.home() / ".freeda" / "mobile_mode.json"))
# Modes the phone's selector offers: every visible mode except ``terminal``
# (its own surface) and ``ambient`` (hidden). Read from the one shared config
# (``context.VISIBLE_MODES``) rather than a second hand-kept list.
_FALLBACK_PHONE_MODES = ("chat", "plan", "work", "research", "review", "voice", "guest", "code")
# Presentation order for the selector; membership still comes from the config.
_PHONE_MODE_ORDER = ("chat", "plan", "work", "research", "review", "voice", "guest", "code")


def phone_modes() -> tuple[str, ...]:
    """The modes the phone offers, from the shared config (terminal excluded)."""
    try:
        visible = {m for m in _mb().ctx.VISIBLE_MODES if m != "terminal"}
    except Exception:  # noqa: BLE001 - a broken config must not empty the selector
        return _FALLBACK_PHONE_MODES
    if not visible:
        return _FALLBACK_PHONE_MODES
    ordered = [m for m in _PHONE_MODE_ORDER if m in visible]
    ordered += [m for m in _mb().ctx.VISIBLE_MODES if m in visible and m not in _PHONE_MODE_ORDER]
    return tuple(ordered)
FORWARDED_EVENTS = {"text", "reasoning", "tool_start", "tool_end", "route", "notice",
                    "brain_switch", "error", "state", "prompt_details",
                    "delegation_start", "delegation_end", "delegation_wait"}


#: C5b: a native code_task's sub-agent events name their parent, agent and child
#: session. They are present only in native code mode, so a flag-0 frame is
#: unchanged; the phone can nest the steps under the parent card when it reads
#: them, and every surface receives the same provenance.
PROVENANCE_KEYS = ("parent_call_id", "agent", "child_session")


def _carry_provenance(frame: dict, info: dict) -> dict:
    """Copy a sub-agent event's provenance onto the surface frame when present."""
    for key in PROVENANCE_KEYS:
        value = info.get(key)
        if value:
            frame[key] = value
    return frame


def _wire_event(kind: str, payload) -> dict:
    """The event as the phone receives it: tool detail kept, but capped.

    The phone used to receive only a tool's name, so its fold could not show
    what a command actually was or what it returned. Args and results stay
    bounded so a large file read cannot flood the socket.
    """
    info = payload if isinstance(payload, dict) else {}
    if kind == "tool_start":
        args = info.get("args")
        try:
            text = json.dumps(args, ensure_ascii=False, default=str)
        except (TypeError, ValueError):
            text = str(args)
        if len(text) > 2000:
            args = text[:2000] + "…"
        return _carry_provenance(
            {"name": str(info.get("name") or "a tool"), "args": args}, info)
    if kind == "tool_end":
        result = info.get("result")
        if isinstance(result, str) and len(result) > 2000:
            result = result[:2000] + "…"
        return _carry_provenance(
            {"name": str(info.get("name") or "a tool"),
             "result": result, "error": info.get("error") is True}, info)
    return info


def _desktop_mode() -> str:
    """The desktop's dominant mode, used until the phone picks its own."""
    try:
        toggles = json.loads(_mb().assistant.P.read_text())
    except (OSError, ValueError, AttributeError):
        return "chat"
    modes = _mb().ctx.active_modes_from_toggles(toggles.get("brain"), toggles.get("work"),
                                          toggles.get("code"))
    for mode in ("code", "work", "plan"):
        if mode in modes:
            return mode
    return "chat"


def _phone_state() -> dict:
    """The phone's own choices: mode, and its chat when not following the desktop."""
    try:
        data = json.loads(_mb().MODE_FILE.read_text())
    except (OSError, ValueError):
        data = {}
    return data if isinstance(data, dict) else {}


def _save_phone_state(**changes) -> None:
    data = {**_phone_state(), **changes}
    _mb().MODE_FILE.parent.mkdir(parents=True, exist_ok=True)
    tmp = _mb().MODE_FILE.with_suffix(f".{os.getpid()}.tmp")
    tmp.write_text(json.dumps(data))
    tmp.replace(_mb().MODE_FILE)


def phone_mode() -> str:
    mode = _phone_state().get("mode")
    return mode if mode in phone_modes() else _desktop_mode()


def set_phone_mode(mode: str) -> str:
    if mode not in phone_modes():
        raise ValueError(f"unknown mode: {mode!r}")
    _save_phone_state(mode=mode)
    return mode


def modes_for(mode: str) -> set:
    return {"chat"} if mode == "chat" else {"chat", mode}


def modes_info() -> dict:
    mode = phone_mode()
    try:
        _mb().ctx.reload_tool_config()
    except Exception:  # noqa: BLE001 - the payload must render regardless
        pass
    info = {"mode": mode, "label": _mb().ctx.label_for_mode(mode),
            "modes": [{"id": m, "label": _mb().ctx.label_for_mode(m), "tier": _mb().ctx.MODE_TIERS.get(m, "")}
                      for m in phone_modes()],
            "models": [str(m) for m in getattr(_mb().ctx, "MODELS", [])]}
    try:
        from freeda_app.runtime import code_backend
        info["codeBackend"] = code_backend.backend()
        info["folder"] = code_backend.workdir()
    except Exception:
        pass
    return info


def push_modes() -> None:
    """Mirror the phone's mode on the mode selector of every connected phone."""
    if _mb().BRIDGE_LOOP is None or not _mb().PHONES:
        return
    info = modes_info()
    asyncio.run_coroutine_threadsafe(
        _mb()._broadcast({"type": "event", "name": "modes", "data": info}), _mb().BRIDGE_LOOP)


def push_event(name: str, data: dict) -> None:
    """Send a named event to every connected phone, from any thread."""
    if _mb().BRIDGE_LOOP is None or not _mb().PHONES:
        return
    asyncio.run_coroutine_threadsafe(
        _mb()._broadcast({"type": "event", "name": name, "data": data}), _mb().BRIDGE_LOOP)


def apply_phone_mode(mode: str) -> str:
    """Freeda's own ``switch_mode``, landing on the phone instead of the desktop."""
    mode = set_phone_mode(mode)
    _mb().log(f"mode -> {mode} (switched by Freeda)")
    push_modes()
    return mode


def code_config() -> dict:
    """Backend, folder and model choices for the phone's mode settings sheet."""
    from freeda_app.runtime import code_backend
    from freeda_app.runtime import codex_agent
    from freeda_app.runtime import copilot_agent

    s = code_backend.settings()
    return {
        "backend": s["backend"],
        "backends": list(code_backend.BACKENDS),
        "folder": code_backend.folder(),
        "workdir": code_backend.workdir(),
        "copilotModel": s.get("copilot_model") or "",
        "codexModel": s.get("codex_model") or "",
        "available": {"opencode": True,
                      "copilot": copilot_agent.available(),
                      "codex": codex_agent.available()},
        "busy": code_backend.holder(code_backend.workdir()),
    }


def set_code_backend(name: str) -> dict:
    from freeda_app.runtime import code_backend
    from freeda_app.runtime import codex_agent
    from freeda_app.runtime import copilot_agent

    chosen = code_backend.set_backend(name)
    # Starting the agent here keeps the first turn from paying for the boot.
    if chosen == "copilot" and copilot_agent.available():
        copilot_agent.agent().start()
    elif chosen == "codex" and codex_agent.available():
        codex_agent.agent().start()
    _mb().log(f"code backend -> {chosen}")
    return code_config()


def set_code_model(backend_name: str, model: str) -> dict:
    from freeda_app.runtime import code_backend

    name = str(backend_name or "").strip().lower()
    if name not in ("copilot", "codex"):
        raise ValueError(f"{name or 'opencode'} has no model setting")
    code_backend.update(**{f"{name}_model": str(model or "")})
    _mb().log(f"{name} model -> {model or 'default'}")
    return code_config()


def code_models(backend_name: str) -> dict:
    """The models the chosen backend offers, as the desktop composer lists them."""
    name = str(backend_name or "").strip().lower()
    if name == "copilot":
        from freeda_app.runtime import copilot_agent
        if not copilot_agent.available():
            return {"models": [], "error": "github-copilot-sdk is not installed"}
        cp = copilot_agent.agent()
        models = cp.models(wait=25.0)
        return {"models": models,
                "error": "" if models else (cp.status().get("error") or "Copilot did not list models")}
    if name == "codex":
        from freeda_app.runtime import codex_agent
        if not codex_agent.available():
            return {"models": [], "error": "Codex CLI not found (npm i -g @openai/codex)"}
        cx = codex_agent.agent()
        models = cx.models(wait=25.0)
        return {"models": models,
                "error": "" if models else (cx.status().get("error") or "Codex did not list models")}
    return {"models": [], "error": "OpenCode uses the model from your brain chain"}


def _system_prompt() -> str:
    inst = getattr(_mb().assistant, "Z", None)
    return getattr(inst, "sp", None) or _mb().assistant.S


# Identity notes appended to the system prompt for a resolved principal. Moved
# verbatim out of the if-chain so the wording lives in ``freeda.prompts.json``.
PRINCIPAL_NOTES: dict[str, str] = _mb().prompts.values("identity.notes")


def _principal_note(principal) -> str:
    """One line naming who is on this surface, so Freeda knows who she answers.

    Data, not instructions: it is appended to the system prompt only for a turn
    that carries a resolved principal (today, Telegram). The owner's own turns
    are unchanged.
    """
    if principal is None:
        return ""
    name = str(getattr(principal, "name", "") or getattr(principal, "id", "") or "someone")
    role = str(getattr(principal, "role", "") or "guest")
    surface_name = str(getattr(principal, "surface", "") or "this device")
    template = PRINCIPAL_NOTES.get(role, PRINCIPAL_NOTES["other"])
    return template.format_map({"name": name, "role": role, "surface_name": surface_name})


# A direct "who am I / who's texting?" question. Matched against the whole
# message so a longer request that merely mentions identity still reaches the
# model; only a bare identity question is answered deterministically.
_IDENTITY_QUESTION = re.compile(
    r"^\s*(?:"
    r"who\s+am\s+i(?:\s+(?:talking|speaking|chatting)\s+to)?"
    r"|who'?s?\s+(?:this|texting|messaging|talking)"
    r"|who\s+is\s+this"
    r"|do\s+you\s+know\s+(?:who\s+i\s+am|me|who\s+you'?re\s+talking\s+to)"
    r")\s*[?.!]*\s*$",
    re.IGNORECASE | re.DOTALL,
)


def _identity_reply(principal, text: str) -> str | None:
    """Answer a bare identity question from the principal, never from memory.

    The model is always told who it is serving, but a small/free model can still
    answer "I don't have your name" from its memory tools. This short-circuits
    the one question that must never be wrong, so who-is-texting is exact.
    """
    if principal is None or not _IDENTITY_QUESTION.match((text or "").strip()):
        return None
    name = str(getattr(principal, "name", "") or getattr(principal, "id", "") or "someone")
    role = str(getattr(principal, "role", "") or "guest")
    surface_name = str(getattr(principal, "surface", "") or "this device").capitalize()
    if role == "owner":
        return f"You're {name} — the owner, here on {surface_name}."
    if role == "family":
        return f"You're {name} — Fred's brother (family), here on {surface_name}."
    if role == "partner":
        return f"You're {name} — Fred's partner, here on {surface_name}."
    return f"You're {name} ({role}), here on {surface_name}."


def _plain(content) -> str:
    if isinstance(content, list):
        return "\n".join(str(p.get("text", "")) for p in content
                         if isinstance(p, dict) and p.get("type") in {"text", "input_text"})
    return content if isinstance(content, str) else ""


def _file_chip(meta: dict) -> dict:
    """A history attachment: name, type and, for images, a small preview."""
    chip = {"name": meta.get("name") or Path(meta.get("path") or "").name,
            "mime": meta.get("mime") or ""}
    path = str(meta.get("path") or "")
    if path and _mb().attachments.guess_mime(chip["name"]).startswith("image/"):
        try:
            chip["uri"] = _mb().attachments.thumbnail(path, 160)["url"]
        except Exception:  # noqa: BLE001 - the chip still shows without a preview
            pass
    return chip


