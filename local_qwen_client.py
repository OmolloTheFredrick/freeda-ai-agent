"""Model client for Freeda's widgets and assistant.

The interface the widgets use is unchanged:
    client.list_models()
    client.chat(messages)
    client.chat_no_think(messages, max_tokens=...)
    client.summarize(title, excerpt)
    (plus client.achat(...) for async callers)

Mode routing (set by `pyclaw-use mode <m>` or the orb buttons, read from
context.current_mode()):

    mode     engine       tools   provider
    chat     PyClaw       memory only  pyclaw.json default
    plan     PyClaw       read-only    pyclaw.json default
    work     PyClaw       full toolset pyclaw.json default
    code     OpenCode CLI none         OpenCode

The legacy brain/work toggles still work; assistant.route_name() maps them
to one of the four mode names. The route passed into chat() is therefore
"chat", "plan", "work", or "code"; ROUTES knows all four.

chat_no_think() / summarize() stay on the lean local path so news summaries
do not burn cloud credits and are never hijacked by code mode.
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import importlib.util
import json
import logging
import os
import re
import subprocess
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

import context as ctx

# The OpenAI SDK is what PyClaw / OpenCode use under the hood. Import its rate
# limit error when available so we can recognise it precisely; fall back to a
# local placeholder so this module still imports if the SDK is missing.
try:  # pragma: no cover - import guard
    from openai import RateLimitError  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    class RateLimitError(Exception):  # type: ignore
        """Placeholder used when the OpenAI SDK is not installed."""

# Logger for Freeda's own API traffic. Attach handlers/filters elsewhere
# (e.g. freeda_debug.log) without changing the call sites below.
logger = logging.getLogger("freeda.api")

DEFAULT_MAX_TOKENS = 1500
DEFAULT_TIMEOUT = 180.0
DEFAULT_AGENT_TIMEOUT = 300.0
DIRECT_MAX_TOKENS = 4096
DIRECT_HISTORY_TURNS = 6
TOKENHARBOR_URL = "https://tokenharbor.ai/v1"
TOKENHARBOR_MODEL = "deepseek-v4.1-flash:free"
OPENCODE_TIMEOUT = float(os.environ.get("FREEDA_OPENCODE_TIMEOUT", "600"))
PLAIN_SYSTEM = "You are Freeda, a precise executive assistant. Lead with the answer. Be brief."


def _thinking_enabled() -> bool:
    """FREEDA_ENABLE_THINKING=0 keeps local Qwen from generating reasoning."""
    value = os.environ.get("FREEDA_ENABLE_THINKING", "0").strip().lower()
    return value in {"1", "true", "yes", "on"}


def _local_endpoint(base_url: Optional[str]) -> bool:
    url = (base_url or "").lower()
    return any(host in url for host in ("127.0.0.1", "localhost", "0.0.0.0", "[::1]"))


def _no_think_body(base_url: Optional[str]) -> dict[str, Any]:
    """Request-level switch understood by mlx-openai-server/Qwen templates."""
    if _thinking_enabled() or not _local_endpoint(base_url):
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
        }
        if model.max_tokens:
            kwargs["max_tokens"] = model.max_tokens
        if model.temperature is not None:
            kwargs["temperature"] = model.temperature
        if tools:
            kwargs["tools"] = tools
        extra = _no_think_body(model.base_url)
        if extra:
            kwargs["extra_body"] = extra

        tool_calls_acc: dict[int, dict[str, Any]] = {}
        current_text = ""

        stream = await client.chat.completions.create(**kwargs)
        async for chunk in stream:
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

            if choice.finish_reason:
                break

        if hasattr(stream, "usage") and stream.usage:
            yield ps.AgentEvent(
                type="message_end",
                usage={
                    "input_tokens": stream.usage.prompt_tokens or 0,
                    "output_tokens": stream.usage.completion_tokens or 0,
                },
            )

        if tool_calls_acc or current_text:
            yield ps._build_completion_event(current_text, tool_calls_acc)

    ps._stream_openai = _stream_openai_no_think
    ps._freeda_no_think = True


_install_pyclaw_no_think()

NO_TOOLS_NOTICE = (
    "\n\nYou have NO tools available in this mode. Do not emit tool-call "
    "syntax (no <tool_call>, <function_call>, <invoke>, or JSON tool blocks). "
    "If a question needs fresh information you cannot know from the conversation, "
    "say so in one sentence and suggest the user switch to Work mode so you can "
    "search or read files."
)

_FAKE_TOOL_CALL_RE = re.compile(
    r"<(?:(?:dots_)?function_call|(?:dots_)?tool_call|invoke)\b.*?</(?:(?:dots_)?function_call|(?:dots_)?tool_call|invoke)>",
    re.DOTALL | re.IGNORECASE,
)


def _strip_fake_tool_calls(text: str) -> str:
    if not text:
        return text
    cleaned = _FAKE_TOOL_CALL_RE.sub("", text).strip()
    return cleaned or text


class APIError(RuntimeError):
    """Raised when the model server, TokenHarbor, OpenCode or PyClaw cannot complete a request."""


class RateLimitAPIError(APIError):
    """Raised on an HTTP 429 / provider rate limit.

    Carries ``provider``, ``model`` and ``retry_after`` so callers can back off
    or surface a clear message instead of hanging.
    """

    def __init__(self, message: str, *, provider: str = "", model: str = "",
                 retry_after: str = "unknown") -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model
        self.retry_after = retry_after


# ---------------------------------------------------------------------------
# pyclaw.json helpers
# ---------------------------------------------------------------------------
def _pyclaw_config() -> dict[str, Any]:
    path = Path.home() / ".pyclaw" / "pyclaw.json"
    if not path.is_file():
        return {}
    try:
        return json.loads(path.read_text())
    except (OSError, json.JSONDecodeError) as exc:
        raise APIError(f"Could not read {path}: {exc}") from exc


def _active_provider_from_config() -> tuple[str, dict[str, Any], str]:
    cfg = _pyclaw_config()
    defaults = cfg.get("agents", {}).get("defaults", {})
    name = str(defaults.get("provider") or "lmstudio")
    model = str(defaults.get("model") or "")
    provider_cfg = cfg.get("models", {}).get("providers", {}).get(name, {}) or {}
    return name, provider_cfg, model


def _tokenharbor_config() -> tuple[str, str, str]:
    cfg = _pyclaw_config()
    provider_cfg = cfg.get("models", {}).get("providers", {}).get("tokenharbor", {}) or {}
    base_url = (os.environ.get("TOKENHARBOR_BASE_URL")
                or provider_cfg.get("baseUrl")
                or TOKENHARBOR_URL).rstrip("/")
    api_key = os.environ.get("TOKENHARBOR_API_KEY") or provider_cfg.get("apiKey") or ""
    model = os.environ.get("TOKENHARBOR_MODEL") or provider_cfg.get("model") or TOKENHARBOR_MODEL
    if not api_key:
        raise APIError(
            "The route needs TokenHarbor, but ~/.pyclaw/pyclaw.json has no "
            "tokenharbor.apiKey. Add one, or switch to a mode that uses the "
            "active provider."
        )
    return base_url, api_key, model


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Route:
    name: str
    engine: str        # "direct" (HTTP to active provider) or "pyclaw" (agent loop)
    tools: bool
    provider: str      # "active", "tokenharbor", or "opencode"
    label: str
    lean: bool = False


# Mode names. `assistant.route_name()` returns these, and `_plan()` maps them
# to the Route objects below.
# No ROUTES dict anymore — modes replace routes entirely.
_OPENCODE_ROUTE = Route("code", "pyclaw", False, "opencode", "OpenCode · code mode")
_AGENT_ROUTE = Route("agent", "pyclaw", True, "active", "PyClaw · active · tools")
_LEAN_ROUTE = Route("lean",  "pyclaw", False, "active", "PyClaw · lean", lean=True)


@dataclass
class _Provider:
    name: str
    base_url: str
    api_key: str
    model: str


# ---------------------------------------------------------------------------
# agent.py (loaded by path)
# ---------------------------------------------------------------------------
_agent_module: Any = None
_agent_lock = threading.Lock()


def _agent() -> Any:
    global _agent_module
    with _agent_lock:
        if _agent_module is None:
            path = Path(os.environ.get("FREEDA_AGENT_PATH") or Path(__file__).resolve().with_name("agent.py"))
            if not path.exists():
                raise APIError(f"agent.py not found at {path} (set FREEDA_AGENT_PATH to its location).")
            spec = importlib.util.spec_from_file_location("freeda_agent", path)
            module = importlib.util.module_from_spec(spec)
            sys.modules["freeda_agent"] = module
            try:
                spec.loader.exec_module(module)
            except Exception as exc:
                sys.modules.pop("freeda_agent", None)
                raise APIError(f"could not import {path.name}: {type(exc).__name__}: {exc}") from exc
            _agent_module = module
        return _agent_module


# ---------------------------------------------------------------------------
# Long-lived event loop
# ---------------------------------------------------------------------------
class _LoopThread:
    _instance: Optional["_LoopThread"] = None
    _guard = threading.Lock()

    def __init__(self) -> None:
        self.loop = asyncio.new_event_loop()
        self.thread = threading.Thread(target=self._run, name="freeda-agent-loop", daemon=True)
        self.thread.start()

    def _run(self) -> None:
        asyncio.set_event_loop(self.loop)
        self.loop.run_forever()

    @classmethod
    def get(cls) -> "_LoopThread":
        with cls._guard:
            if cls._instance is None:
                cls._instance = cls()
            return cls._instance


def _is_reasoning_leak(text: str) -> bool:
    return text.lstrip().lower().startswith(("thinking process", "<think>", "</think>"))


def _emitter(on_event: Optional[Callable[[str, dict], None]]) -> Callable[..., None]:
    def emit(kind: str, **payload: Any) -> None:
        if on_event is not None:
            try:
                on_event(kind, payload)
            except Exception:
                pass
    return emit


# ---------------------------------------------------------------------------
# Rate-limit detection & reporting (HTTP 429 / provider throttling)
# ---------------------------------------------------------------------------
def _retry_after_seconds(exc: Exception) -> str:
    """Best-effort extraction of a Retry-After value from an error."""
    headers = None
    response = getattr(exc, "response", None)
    if response is not None:
        headers = getattr(response, "headers", None)
    if headers is None:
        headers = getattr(exc, "headers", None)  # urllib.error.HTTPError
    if headers is not None:
        try:
            value = headers.get("retry-after") or headers.get("Retry-After")
        except Exception:
            value = None
        if value:
            return str(value).strip()
    return "unknown"


def _is_rate_limit_error(exc: Exception) -> bool:
    """True when ``exc`` looks like an HTTP 429 / rate-limit failure."""
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        return True
    status = getattr(exc, "status_code", None) or getattr(exc, "code", None)
    if status == 429:
        return True
    text = str(exc).lower()
    return "429" in text or "rate limit" in text or "too many requests" in text


def _handle_rate_limit(exc: Exception, provider: str, model: str,
                       emit: Optional[Callable[..., None]] = None) -> bool:
    """Log/print/emit a rate-limit notice. Returns True if it was a 429.

    Never raises: all reporting is best-effort so callers can safely decide
    whether to retry or exit.
    """
    try:
        if not _is_rate_limit_error(exc):
            return False
        retry_after = _retry_after_seconds(exc)
        logger.warning(
            "Rate limit hit! Provider: %s | Model: %s | Retry after: %ss",
            provider, model, retry_after,
        )
        message = f"Rate limited by {provider}. Retry after {retry_after}s."
        try:
            print(f"\n[Freeda] \u26a0\ufe0f {message}\n", flush=True)
        except Exception:
            pass
        if emit is not None:
            try:
                emit("error", error=message)
            except Exception:
                pass
        return True
    except Exception:  # pragma: no cover - reporting must never break a call
        return False


# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------
class LocalLMClient:
    def __init__(
        self,
        base_url: Optional[str] = None,
        model: Optional[str] = None,
        timeout: float = DEFAULT_TIMEOUT,
        max_tokens: int = DEFAULT_MAX_TOKENS,
        temperature: float = 0.3,
        provider: str = "openai",
        api_key: Optional[str] = None,
        *,
        use_tools: bool = True,
        persist: bool = True,
        agent_timeout: float = DEFAULT_AGENT_TIMEOUT,
        verbose: bool = True,
    ) -> None:
        self._explicit_base_url = base_url.rstrip("/") if base_url else None
        self._explicit_model = model
        self._explicit_api_key = api_key
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.provider = provider
        self.use_tools = use_tools
        self.persist = persist
        self.agent_timeout = agent_timeout
        self.verbose = verbose

        self._tools: Optional[list] = None
        self._tools_mode: Optional[str] = None
        self._active_modes: set[str] = {"chat"}
        self._tool_report: tuple = ([], [])
        self._tools_lock = threading.Lock()
        self._sessions: dict[str, Any] = {}
        self._session_lock = threading.Lock()
        self._run_lock: Optional[asyncio.Lock] = None
        self._models_checked = 0.0
        self._models_checked_name = ""
        self._reasoning_tip_shown = False
        self._direct_history: list[tuple[str, str]] = []
        self._direct_lock = threading.Lock()

    # ------------------------------------------------------------------ logging
    def _log(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)

    # ----------------------------------------------------------- active provider
    def _active_provider(self) -> _Provider:
        if self._explicit_base_url and self._explicit_model:
            return _Provider("explicit", self._explicit_base_url,
                             self._explicit_api_key or "lm-studio", self._explicit_model)
        name, cfg, model = _active_provider_from_config()
        base_url = (self._explicit_base_url or cfg.get("baseUrl") or "").rstrip("/")
        api_key = self._explicit_api_key or cfg.get("apiKey") or "lm-studio"
        model_id = self._explicit_model or model
        if name == "opencode":
            return _Provider("opencode", "", api_key, model_id or "opencode/beam-free")
        if not base_url:
            raise APIError(
                f"pyclaw.json selects provider '{name}' but it has no baseUrl. "
                "Run `pyclaw-use <provider>` or edit ~/.pyclaw/pyclaw.json."
            )
        if not model_id:
            raise APIError(
                f"pyclaw.json selects provider '{name}' but has no model. "
                "Run `pyclaw-use <provider> <model>`."
            )
        return _Provider(name, base_url, api_key, model_id)

    def _tokenharbor_provider(self) -> _Provider:
        base_url, api_key, model = _tokenharbor_config()
        return _Provider("tokenharbor", base_url, api_key, model)

    def _opencode_provider(self) -> _Provider:
        model = os.environ.get("FREEDA_OPENCODE_MODEL", "opencode/beam-free")
        return _Provider("opencode", "", "none", model)

    def _provider_for_route(self, plan: Route) -> _Provider:
        if plan.provider == "tokenharbor":
            return self._tokenharbor_provider()
        if plan.provider == "opencode":
            return self._opencode_provider()
        return self._active_provider()

    def _is_opencode(self, prov: _Provider) -> bool:
        if prov.name == "opencode":
            return True
        if not prov.base_url and prov.model.lower().startswith("opencode/"):
            return True
        return False

    # ------------------------------------------------------------- model config
    def _model_config(self, prov: _Provider, max_tokens: Optional[int] = None,
                      agent_mode: bool = False) -> Any:
        fa = _agent()
        allowed = set(fa.model_fields())
        values: dict[str, Any] = {
            "provider": self.provider,
            "model_id": prov.model,
            "api_key": prov.api_key,
            "base_url": prov.base_url,
            "temperature": self.temperature,
        }
        if agent_mode:
            env_tokens = os.environ.get("FREEDA_MAX_TOKENS")
            limit = int(env_tokens) if env_tokens else max_tokens
        else:
            limit = max_tokens if max_tokens is not None else self.max_tokens
        if limit is not None and (not allowed or "max_tokens" in allowed):
            values["max_tokens"] = limit
        if allowed:
            values = {k: v for k, v in values.items() if k in allowed}
        env_name = "TOKENHARBOR_MODEL_EXTRA" if prov.name == "tokenharbor" else "FREEDA_MODEL_EXTRA"
        extra = os.environ.get(env_name)
        if extra:
            try:
                values.update(json.loads(extra))
            except json.JSONDecodeError as exc:
                raise APIError(f"{env_name} is not valid JSON: {exc}") from exc
        try:
            return fa.ModelConfig(**values)
        except Exception as exc:
            raise APIError(f"invalid ModelConfig {sorted(values)}: {type(exc).__name__}: {exc}") from exc

    # ------------------------------------------------------------------- models
    def list_models(self) -> list[dict[str, Any]]:
        prov = self._active_provider()
        if prov.name == "opencode":
            raise APIError("The active provider is opencode; it does not expose /models.")
        request = urllib.request.Request(f"{prov.base_url}/models",
                                         headers={"Accept": "application/json"})
        try:
            with urllib.request.urlopen(request, timeout=min(self.timeout, 10)) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise APIError(f"{prov.name} HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise APIError(
                f"Could not reach {prov.name} at {prov.base_url}. "
                "Check the server and the baseUrl in pyclaw.json."
            ) from exc
        models = data.get("data", [])
        if not isinstance(models, list):
            raise APIError(f"Unexpected /models response from {prov.name}: {data!r}")
        return models

    def _resolve_model(self) -> str:
        prov = self._active_provider()
        if prov.name == "opencode":
            return prov.model
        if prov.name == "mlx":
            if (time.monotonic() - self._models_checked < 60
                    and self._models_checked_name == prov.name):
                return prov.model
            try:
                models = self.list_models()
            except APIError:
                return prov.model
            available = [str(item.get("id", "")) for item in models
                         if isinstance(item, dict) and item.get("id")]
            self._models_checked = time.monotonic()
            self._models_checked_name = prov.name
            if not available:
                print(f"[{prov.name}] /v1/models returned no models; "
                      f"using configured {prov.model!r}", flush=True)
                return prov.model
            if prov.model not in available:
                print(f"[{prov.name}] Configured model {prov.model!r} is not in "
                      f"{available!r}; keeping the configured ID.", flush=True)
            return prov.model
        if (time.monotonic() - self._models_checked < 60
                and self._models_checked_name == prov.name):
            return prov.model
        models = self.list_models()
        available = [str(item.get("id", "")) for item in models
                     if isinstance(item, dict) and item.get("id")]
        if not available:
            raise APIError(f"{prov.name} returned no models.")
        self._models_checked = time.monotonic()
        self._models_checked_name = prov.name
        if prov.model not in available:
            print(f"[{prov.name}] Configured model {prov.model!r} is not in "
                  f"{available!r}; keeping the configured ID.")
        return prov.model

    # -------------------------------------------------------------------- tools
    def get_tools(self) -> list:
        fa = _agent()
        with self._tools_lock:
            if self._tools is None or self._tools_mode != self._active_modes:
                found, modules, skipped = fa.discover_tools()
                tools, left_out = fa.select_tools(found, modules)
                # Apply combined mode filter
                combined = ctx.combined_tools(self._active_modes)
                if combined is not None:
                    combined_set = set(combined)
                    filtered = []
                    for t in tools:
                        if t.name in combined_set:
                            filtered.append(t)
                        else:
                            left_out.append((t.name, f"mode:{sorted(self._active_modes)}"))
                    tools = filtered
                self._tools, self._tool_report = tools, (left_out, skipped)
                self._tools_mode = set(self._active_modes)
                self._log(f"[freeda] modes={self._active_modes} tools={len(tools)}: "
                          f"{[t.name for t in tools]}")
                if left_out:
                    self._log("[freeda] left out: "
                              + ", ".join(f"{n} ({m})" for n, m in left_out))
                for what, why in skipped:
                    self._log("[freeda] not loaded: " + f"{what} - {why}")
            return list(self._tools)

    def reload_tools(self) -> list:
        with self._tools_lock:
            self._tools = None
            self._tools_mode = None
        return self.get_tools()

    def describe_tools(self) -> list[dict[str, str]]:
        fa = _agent()
        return [{"name": t.name, "description": fa._describe(t, 200)} for t in self.get_tools()]

    def _get_session(self, provider: str) -> Any:
        with self._session_lock:
            if provider not in self._sessions:
                fa = _agent()
                if provider == "lmstudio":
                    self._sessions[provider] = fa.get_session(persist=True)
                else:
                    path = fa.SESSION_DIR / f"freeda-{provider}.jsonl"
                    session = fa.SessionManager.open(path)
                    if not path.exists() or path.stat().st_size == 0:
                        session.write_header()
                    self._sessions[provider] = session
            return self._sessions[provider]

    # ----------------------------------------------------------------- messages
    @staticmethod
    def _text_of(content: Any) -> str:
        if isinstance(content, list):
            return "\n".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
            )
        return content if isinstance(content, str) else str(content)

    @classmethod
    def _split_messages(cls, messages: list[dict[str, Any]]) -> tuple[str | None, str]:
        system_parts: list[str] = []
        conversation_parts: list[str] = []
        for message in messages:
            if not isinstance(message, dict):
                continue
            role = str(message.get("role", "user")).strip().lower()
            content = cls._text_of(message.get("content", ""))
            if not content.strip():
                continue
            if role == "system":
                system_parts.append(content.strip())
            elif role == "assistant":
                conversation_parts.append(f"Previous assistant response:\n{content.strip()}")
            elif role == "tool":
                conversation_parts.append(f"Tool result:\n{content.strip()}")
            else:
                conversation_parts.append(f"User:\n{content.strip()}")
        system_prompt = "\n\n".join(system_parts).strip() or None
        prompt = "\n\n".join(conversation_parts).strip()
        if not prompt:
            raise APIError("At least one non-empty user message is required.")
        return system_prompt, prompt

    @classmethod
    def _last_user(cls, messages: list[dict[str, Any]]) -> str:
        for message in reversed(messages):
            if isinstance(message, dict) and str(message.get("role", "user")).lower() == "user":
                text = cls._text_of(message.get("content", "")).strip()
                if text:
                    return text
        return ""

    # ---------------------------------------------------------- PyClaw one turn
    async def _drain(self, *, prompt, session, model_config, system_prompt,
                     tools, max_turns, on_event) -> dict[str, Any]:
        fa = _agent()
        emit = _emitter(on_event)
        filt = fa.ReasoningFilter(hold=(fa.THINK_MODE != "stream"))
        segments: list[str] = []
        current = ""
        final_text: Optional[str] = None
        last_error: Optional[str] = None
        tool_calls: list[str] = []

        def close_segment() -> None:
            nonlocal current
            current += filt.end_segment()
            if current.strip():
                segments.append(current)
            current = ""

        kwargs: dict[str, Any] = dict(
            prompt=prompt, session=session, model=model_config,
            system_prompt=system_prompt, tools=tools,
        )
        if max_turns:
            kwargs["max_turns"] = max_turns
        elif os.environ.get("FREEDA_MAX_TURNS"):
            kwargs["max_turns"] = int(os.environ["FREEDA_MAX_TURNS"])

        try:
            async for event in fa.run_agent(**kwargs):
                etype = str(getattr(event, "type", "") or "").lower()
                delta = fa._first(event, "delta", "text")
                name = fa._first(event, "name", "tool_name")
                if etype in fa.TEXT_EVENTS and isinstance(delta, str):
                    was_hiding = filt.hiding
                    visible = filt.feed(delta)
                    current += visible
                    if was_hiding and not visible:
                        emit("reasoning", text=delta)
                    elif was_hiding and "</think>" in delta:
                        emit("reasoning", text=delta.split("</think>", 1)[0])
                    if visible:
                        emit("text", text=visible)
                elif etype in fa.TOOL_START and name:
                    close_segment()
                    tool_calls.append(name)
                    args = fa._first(event, "args", "arguments", "input")
                    self._log(f"[tool] {name}" + (f" {fa._short(args, 100)}" if args else "") + " ...")
                    emit("tool_start", name=name, args=args)
                elif etype in fa.TOOL_END and name:
                    self._log(f"[tool done] {name}")
                    emit("tool_end", name=name)
                elif etype in fa.ERROR_EVENTS:
                    last_error = str(fa._first(event, "error", "message")
                                     or fa._short(fa._event_dict(event)))
                    self._log(f"[error] {last_error}")
                    emit("error", error=last_error)
                elif etype in fa.DONE_EVENTS:
                    content = fa._first(event, "content", "text")
                    if isinstance(content, str) and content.strip():
                        final_text = content
                    close_segment()
        except APIError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            provider = getattr(model_config, "provider", "") or "pyclaw"
            model = getattr(model_config, "model_id", "") or "unknown"
            if _handle_rate_limit(exc, provider, model, emit=emit):
                raise RateLimitAPIError(
                    f"Rate limited by {provider} ({model}). "
                    f"Retry after {_retry_after_seconds(exc)}s.",
                    provider=provider, model=model,
                    retry_after=_retry_after_seconds(exc),
                ) from exc
            raise APIError(f"PyClaw request failed ({type(exc).__name__}): {exc}") from exc

        close_segment()
        answer = _strip_fake_tool_calls((segments[-1] if segments else (final_text or "")).strip())
        return {"answer": answer, "tools": tool_calls, "error": last_error,
                "reasoning_seen": filt.reasoning_segments > 0}

    # ------------------------------------------------------------- OpenCode path
    async def _run_opencode(self, messages: list[dict[str, Any]], use_tools: bool,
                            on_event, provider: _Provider) -> dict[str, Any]:
        fa = _agent()
        caller_system, flat_prompt = self._split_messages(messages)
        user_text = self._last_user(messages) or flat_prompt
        session = fa.SessionManager.in_memory()
        model_config = self._model_config(provider, agent_mode=use_tools)
        tools = self.get_tools() if use_tools else []
        emit = _emitter(on_event)
        try:
            answer = await fa.chat(prompt=user_text, session=session, tools=tools,
                                   model=model_config, debug=False)
        except Exception as exc:
            if _handle_rate_limit(exc, provider.name, provider.model, emit=emit):
                raise RateLimitAPIError(
                    f"Rate limited by {provider.name} ({provider.model}). "
                    f"Retry after {_retry_after_seconds(exc)}s.",
                    provider=provider.name, model=provider.model,
                    retry_after=_retry_after_seconds(exc),
                ) from exc
            raise
        answer = _strip_fake_tool_calls(answer)
        if on_event is not None and answer:
            try:
                on_event("text", {"text": answer})
            except Exception:
                pass
        return {
            "id": "", "object": "chat.completion", "model": provider.model,
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": answer or ""},
                         "finish_reason": "stop"}],
            "usage": None, "tools_used": [], "route": "opencode",
            "provider": "opencode",
        }

    # --------------------------------------------------------------- PyClaw turn
    async def _run_pyclaw(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                          plan: Route, on_event) -> dict[str, Any]:
        fa = _agent()
        loop = asyncio.get_running_loop()
        prov = self._provider_for_route(plan)

        if self._is_opencode(prov):
            return await self._run_opencode(messages, plan.tools, on_event, prov)

        if not prov.base_url:
            raise APIError(
                f"Provider '{prov.name}' has no baseUrl in ~/.pyclaw/pyclaw.json. "
                "Run `pyclaw-use <provider>` to fix the active provider, or "
                "check the models.providers entry."
            )

        await loop.run_in_executor(None, self._resolve_model)
        caller_system, flat_prompt = self._split_messages(messages)
        user_text = self._last_user(messages) or flat_prompt
        persistent = not plan.lean

        if plan.tools:
            tools = await loop.run_in_executor(None, self.get_tools)
            # Filter by combined mode tool set
            import context as ctx
            combined = ctx.combined_tools(self._active_modes)
            if combined is not None:
                combined_set = set(combined)
                tools = [t for t in tools if t.name in combined_set]
            names = {t.name for t in tools}
            system = fa.build_system_prompt(tools)
            if caller_system:
                system += f"\n## Additional instructions\n{caller_system}\n"
            needed = fa.expects_tool(user_text, names)
            if needed:
                system += fa.WEB_TOOL_HINT
        else:
            tools, needed = [], ""
            base_system = caller_system or PLAIN_SYSTEM
            if plan.lean:
                system = base_system
            else:
                system = base_system + NO_TOOLS_NOTICE

        if persistent and self.persist:
            session = self._get_session(prov.name)
            prompt = user_text
        else:
            session = fa.SessionManager.in_memory()
            prompt = flat_prompt
        max_turns = 1 if plan.lean else None

        budget = max_tokens
        attempts = 2 if plan.lean else 1
        result: dict[str, Any] = {}
        for attempt in range(attempts):
            if attempt:
                base = budget if budget is not None else self.max_tokens
                budget = min(max(base * 4, 2048), 8192)
                self._log(f"[freeda] retrying with max_tokens={budget}")
                session = fa.SessionManager.in_memory()
            model_config = self._model_config(prov, max_tokens=budget,
                                              agent_mode=not plan.lean)
            result = await self._drain(
                prompt=prompt, session=session, model_config=model_config,
                system_prompt=system, tools=tools, max_turns=max_turns,
                on_event=on_event,
            )
            if result["answer"] and not _is_reasoning_leak(result["answer"]):
                break

        answer = result["answer"]
        self._check_answer(answer, result["error"])

        if needed and not result["tools"]:
            self._log(f"[hint] '{needed}' looked needed but the model answered "
                      "without a tool call.")
        self._reasoning_tip(result["reasoning_seen"])
        return self._payload(answer, plan, prov, result["tools"],
                             getattr(session, "session_id", ""))

    # --------------------------------------------------- direct (no PyClaw loop)
    def _stream_completion(self, messages: list[dict[str, str]], max_tokens: int,
                           emit, prov: _Provider) -> tuple[str, bool]:
        fa = _agent()
        body = json.dumps({
            "model": prov.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": max_tokens,
            "stream": True,
            **_no_think_body(prov.base_url),
        }).encode()
        request = urllib.request.Request(
            f"{prov.base_url}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json",
                     "Authorization": f"Bearer {prov.api_key}"},
            method="POST",
        )
        filt = fa.ReasoningFilter(hold=(fa.THINK_MODE != "stream"))
        answer = ""
        field_reasoning = False
        try:
            with urllib.request.urlopen(request, timeout=self.timeout) as response:
                for raw in response:
                    line = raw.decode("utf-8", "replace").strip()
                    if not line.startswith("data:"):
                        continue
                    payload = line[5:].strip()
                    if payload == "[DONE]":
                        break
                    try:
                        chunk = json.loads(payload)
                    except json.JSONDecodeError:
                        continue
                    if "error" in chunk:
                        raise APIError(str(chunk["error"]))
                    choices = chunk.get("choices") or []
                    if not choices:
                        continue
                    delta = choices[0].get("delta") or {}
                    reasoning = delta.get("reasoning_content") or delta.get("reasoning")
                    if reasoning:
                        field_reasoning = True
                        emit("reasoning", text=reasoning)
                    text = delta.get("content")
                    if text:
                        was_hiding = filt.hiding
                        visible = filt.feed(text)
                        if was_hiding and not visible:
                            emit("reasoning", text=text)
                        elif was_hiding and "</think>" in text:
                            emit("reasoning", text=text.split("</think>", 1)[0])
                        if visible:
                            answer += visible
                            emit("text", text=visible)
        except urllib.error.HTTPError as exc:
            if exc.code == 429:
                _handle_rate_limit(exc, prov.name, prov.model, emit=emit)
                retry_after = _retry_after_seconds(exc)
                raise RateLimitAPIError(
                    f"{prov.name} rate limited (HTTP 429). Retry after {retry_after}s.",
                    provider=prov.name, model=prov.model, retry_after=retry_after,
                ) from exc
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise APIError(f"{prov.name} HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise APIError(
                f"Could not reach {prov.name} at {prov.base_url}. "
                "Check the server and the baseUrl in pyclaw.json."
            ) from exc
        answer += filt.end_segment()
        return _strip_fake_tool_calls(answer.strip()), field_reasoning or filt.reasoning_segments > 0

    def _run_direct(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                    on_event) -> dict[str, Any]:
        emit = _emitter(on_event)
        prov = self._active_provider()
        caller_system, flat_prompt = self._split_messages(messages)
        user_text = self._last_user(messages) or flat_prompt

        if self._is_opencode(prov):
            fa = _agent()
            session = fa.SessionManager.in_memory()
            model_config = self._model_config(prov, agent_mode=False)
            try:
                answer = asyncio.run(fa.chat(prompt=user_text, session=session,
                                             tools=[], model=model_config, debug=False))
            except Exception as exc:
                if _handle_rate_limit(exc, prov.name, prov.model, emit=emit):
                    raise RateLimitAPIError(
                        f"Rate limited by {prov.name} ({prov.model}). "
                        f"Retry after {_retry_after_seconds(exc)}s.",
                        provider=prov.name, model=prov.model,
                        retry_after=_retry_after_seconds(exc),
                    ) from exc
                raise
            answer = _strip_fake_tool_calls(answer)
            if on_event is not None and answer:
                try:
                    on_event("text", {"text": answer})
                except Exception:
                    pass
            self._check_answer(answer, None)
            return self._payload(answer, _LEAN_ROUTE, prov, [], "")

        if not prov.base_url:
            raise APIError(
                f"Provider '{prov.name}' has no baseUrl in ~/.pyclaw/pyclaw.json. "
                "Run `pyclaw-use <provider>`."
            )

        self._resolve_model()

        system_text = caller_system or PLAIN_SYSTEM
        convo: list[dict[str, str]] = [
            {"role": "system", "content": system_text + NO_TOOLS_NOTICE},
            {"role": "user", "content": user_text},
        ]

        budget = max_tokens if max_tokens is not None else DIRECT_MAX_TOKENS
        answer, seen = "", False
        for attempt in range(2):
            if attempt:
                budget = min(max(budget * 2, 4096), 8192)
                self._log(f"[freeda] retrying with max_tokens={budget}")
            answer, seen = self._stream_completion(convo, budget, emit, prov)
            if answer and not _is_reasoning_leak(answer):
                break
        self._check_answer(answer, None)
        self._reasoning_tip(seen)

        return self._payload(answer, _LEAN_ROUTE, prov, [], "")

    def clear_direct_history(self) -> None:
        with self._direct_lock:
            self._direct_history.clear()

    # ------------------------------------------------------------------- shared
    def _check_answer(self, answer: str, error: Optional[str]) -> None:
        if answer and not _is_reasoning_leak(answer):
            return
        if error:
            raise APIError(error)
        if answer:
            raise APIError(
                "The model used its whole token budget on reasoning. Turn thinking "
                "off in the server, set FREEDA_THINK_MODE=stream, or raise "
                "FREEDA_MAX_TOKENS."
            )
        raise APIError(
            "The model returned no assistant text. Run agent.py with "
            "FREEDA_DEBUG=1 to inspect the event payloads."
        )

    def _reasoning_tip(self, seen: bool) -> None:
        if seen and not self._reasoning_tip_shown:
            self._reasoning_tip_shown = True
            self._log("[tip] the model is reasoning before every reply. Turning "
                      "thinking off (then FREEDA_THINK_MODE=stream) speeds things up.")

    def _payload(self, answer: str, plan: Route, prov: _Provider,
                 tools_used: list, session_id: str) -> dict[str, Any]:
        return {
            "id": session_id,
            "object": "chat.completion",
            "model": f"{prov.name}/{prov.model}",
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": answer},
                "finish_reason": "stop",
            }],
            "usage": None,
            "tools_used": tools_used,
            "route": plan.name,
            "provider": prov.name,
        }

    def _resolve(self, modes: set[str], use_tools: Optional[bool] = None) -> Route:
        """Resolve active modes into a Route."""
        import context as ctx
        is_code = "code" in modes
        has_tools = ctx.needs_tools(modes) if use_tools is None else use_tools
        persistent = ctx.needs_memory(modes)
        if is_code:
            return Route("code", "pyclaw", False, "opencode",
                        "OpenCode · code mode", lean=False)
        if has_tools:
            return Route("modes", "pyclaw", True, "active",
                        ctx.label_for_modes(modes), lean=False)
        return Route("modes", "pyclaw", False, "active",
                    ctx.label_for_modes(modes), lean=False)

    def _timeout_for(self, plan: Route) -> float:
        if plan.provider == "opencode":
            return max(self.agent_timeout, OPENCODE_TIMEOUT)
        return self.agent_timeout if (plan.engine == "pyclaw" and not plan.lean) else self.timeout

    async def _run_chat(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                        modes: set[str], on_event) -> dict[str, Any]:
        emit = _emitter(on_event)
        plan = self._resolve(modes)
        self._active_modes = set(modes)

        if plan.provider == "opencode":
            emit("route", label=plan.label, route=plan.name)
            return await self._run_opencode(messages, plan.tools, on_event, self._opencode_provider())

        prov = self._active_provider()
        if self._is_opencode(prov):
            emit("route", label=plan.label, route=plan.name)
            return await self._run_opencode(messages, plan.tools, on_event, prov)

        emit("route", label=plan.label, route=plan.name)
        return await self._run_pyclaw(messages, max_tokens, plan, on_event)

    async def _guarded(self, messages, max_tokens, modes, on_event) -> dict[str, Any]:
        plan = self._resolve(modes)
        if plan.engine == "pyclaw" and not plan.lean and self.persist:
            if self._run_lock is None:
                self._run_lock = asyncio.Lock()
            async with self._run_lock:
                return await self._run_chat(messages, max_tokens, modes, on_event)
        return await self._run_chat(messages, max_tokens, modes, on_event)

    # --------------------------------------------------------------- public API
    async def achat(self, messages, max_tokens=None, use_tools=None,
                    on_event=None, modes=None) -> dict[str, Any]:
        if modes is None:
            modes = {"chat"}
        self._active_modes = set(modes)
        plan = self._resolve(modes, use_tools)
        future = asyncio.run_coroutine_threadsafe(
            self._guarded(messages, max_tokens, modes, on_event), _LoopThread.get().loop
        )
        timeout = self._timeout_for(plan)
        try:
            return await asyncio.wait_for(asyncio.wrap_future(future), timeout=timeout)
        except asyncio.TimeoutError as exc:
            future.cancel()
            raise APIError(f"request timed out after {timeout:.0f}s") from exc

    def chat(self, messages, max_tokens=None, use_tools=None, on_event=None,
             modes=None, *, _plan_override=None) -> dict[str, Any]:
        if modes is None:
            modes = {"chat"}
        self._active_modes = set(modes)
        plan = _plan_override or self._resolve(modes, use_tools)
        loop_thread = _LoopThread.get()
        if threading.current_thread() is loop_thread.thread:
            raise APIError("chat() was called from the agent loop itself; "
                           "use `await client.achat(...)`.")
        future = asyncio.run_coroutine_threadsafe(
            self._guarded(messages, max_tokens, modes, on_event), loop_thread.loop
        )
        timeout = self._timeout_for(plan)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise APIError(f"request timed out after {timeout:.0f}s") from exc

    def chat_no_think(self, messages, max_tokens: int = 200) -> dict[str, Any]:
        """Lean one-shot path used for news summaries and short widgets."""
        return self.chat(messages, max_tokens=max_tokens, modes={"chat"})

    @staticmethod
    def _message_content(message: dict[str, Any]) -> str:
        content = message.get("content", "")
        return content.strip() if isinstance(content, str) else str(content).strip()

    def summarize(self, title: str, excerpt: str) -> str:
        messages = [
            {"role": "system", "content": (
                "You are a careful technology-news editor. Summarize only what "
                "the supplied title and excerpt support. Do not invent facts. "
                "Write two concise sentences, or one if the excerpt is too short."
            )},
            {"role": "user", "content": (
                f"Article title: {title}\n\nArticle excerpt: {excerpt[:3500]}"
            )},
        ]
        result = self.chat(messages, use_tools=False)
        return self._message_content(result["choices"][0]["message"])