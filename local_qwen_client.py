"""Qwen client for Freeda: direct LM Studio, or PyClaw (local or TokenHarbor).

The interface the widgets use is unchanged:
    client.list_models()
    client.chat(messages)
    client.chat_no_think(messages, max_tokens=...)
    client.summarize(title, excerpt)
    (plus client.achat(...) for async callers)

New: chat(..., route=...) picks how a request is answered. The orb's two mode
buttons map onto these routes:

    Brain  Work   route         engine                         tools
    off    off    "direct"      Qwen on LM Studio, no PyClaw   no
    on     off    "brain"       PyClaw, local Qwen             no
    off    on     "work"        PyClaw, local Qwen             yes
    on     on     "brain+work"  PyClaw, TokenHarbor (cloud)    yes

Without route=, behaviour is as before: chat() is the full local agent,
chat_no_think()/summarize() are the lean one-shot path used for news summaries.

Everything PyClaw-related reuses agent.py (imported, not copied): tool discovery,
the tool-first system prompt, the reasoning filter and the event sets.

Persistent PyClaw sessions are kept per provider (freeda.jsonl for LM Studio,
freeda-tokenharbor.jsonl for TokenHarbor) so local conversations and tool output
are never replayed to the cloud when you switch modes.

TokenHarbor settings come from ~/.pyclaw/pyclaw.json (models.providers.tokenharbor:
apiKey, baseUrl, optional model) or TOKENHARBOR_API_KEY / TOKENHARBOR_BASE_URL /
TOKENHARBOR_MODEL. Extra ModelConfig fields: FREEDA_MODEL_EXTRA applies to LM Studio,
TOKENHARBOR_MODEL_EXTRA to TokenHarbor.

Progress events (on_event(kind, payload)): "route", "reasoning", "text",
"tool_start", "tool_end", "error".
"""
from __future__ import annotations

import asyncio
import concurrent.futures
import importlib.util
import json
import os
import sys
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

DEFAULT_MAX_TOKENS = 1500
DEFAULT_TIMEOUT = 180.0
DEFAULT_AGENT_TIMEOUT = 300.0
DIRECT_MAX_TOKENS = 4096          # the direct path has no agent loop, but reasoning still needs room
DIRECT_HISTORY_TURNS = 6          # the direct path keeps the last few exchanges in memory
TOKENHARBOR_URL = "https://tokenharbor.ai/v1"
TOKENHARBOR_MODEL = "deepseek-v4.1-flash:free"
PLAIN_SYSTEM = "You are Freeda, a precise executive assistant. Lead with the answer. Be brief."


class APIError(RuntimeError):
    """Raised when the local model server, TokenHarbor or PyClaw cannot complete a request."""


def _local_config() -> dict[str, Any]:
    """Read the same backend config used by the Freeda CLI."""
    candidates = [
        Path.cwd() / "freeda.config.json",
        Path(__file__).resolve().with_name("freeda.config.json"),
        Path.home() / ".freeda" / "config.json",
    ]
    for path in candidates:
        if not path.is_file():
            continue
        try:
            data = json.loads(path.read_text())
        except (OSError, json.JSONDecodeError) as exc:
            raise APIError(f"Could not read local backend config {path}: {exc}") from exc
        if not isinstance(data, dict):
            raise APIError(f"Local backend config must contain a JSON object: {path}")
        return data
    return {}


def _local_connection(base_url: Optional[str], model: Optional[str]) -> tuple[str, str]:
    """Resolve endpoint and model from explicit args, env overrides, or Freeda config."""
    config = _local_config()
    configured_host = str(config.get("host") or os.environ.get("FREEDA_HOST") or "127.0.0.1")
    configured_port = config.get("port") or os.environ.get("FREEDA_PORT")
    if ":" in configured_host and not configured_host.startswith("["):
        configured_host = f"[{configured_host}]"
    config_url = (
        f"http://{configured_host}:{configured_port}/v1" if configured_port else None
    )
    resolved_url = (base_url or os.environ.get("FREEDA_LOCAL_BASE_URL") or config_url or "").rstrip("/")
    resolved_model = model or os.environ.get("FREEDA_LOCAL_MODEL") or str(config.get("model") or "")
    if not resolved_url:
        raise APIError(
            "No local model endpoint is configured. Set backend, host, and port in "
            "freeda.config.json (or set FREEDA_LOCAL_BASE_URL)."
        )
    if not resolved_model:
        raise APIError(
            "No local model is configured. Set model in freeda.config.json "
            "(or set FREEDA_LOCAL_MODEL)."
        )
    return resolved_url, resolved_model


# ---------------------------------------------------------------------------
# Routes
# ---------------------------------------------------------------------------
@dataclass(frozen=True)
class Route:
    name: str
    engine: str        # "direct" (HTTP to LM Studio) or "pyclaw"
    tools: bool
    provider: str      # "lmstudio" or "tokenharbor"
    label: str
    lean: bool = False  # one-shot: in-memory session, one turn, retry on budget exhaustion


ROUTES: dict[str, Route] = {
    "direct":     Route("direct", "direct", False, "lmstudio", "Qwen · direct"),
    "brain":      Route("brain", "pyclaw", False, "lmstudio", "PyClaw · local · no tools"),
    "work":       Route("work", "pyclaw", True, "lmstudio", "PyClaw · local · tools"),
    "brain+work": Route("brain+work", "pyclaw", True, "tokenharbor", "PyClaw · TokenHarbor · tools"),
}
_AGENT_ROUTE = Route("agent", "pyclaw", True, "lmstudio", "PyClaw · local · tools")
_LEAN_ROUTE = Route("lean", "pyclaw", False, "lmstudio", "PyClaw · local", lean=True)


@dataclass
class _Provider:
    name: str
    base_url: str
    api_key: str
    model: str


# ---------------------------------------------------------------------------
# agent.py (loaded by path so it works from any working directory)
# ---------------------------------------------------------------------------
_agent_module: Any = None
_agent_lock = threading.Lock()


def _agent() -> Any:
    """Load agent.py once; its helpers are the single source of truth."""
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
# One long-lived event loop for every agent run
# ---------------------------------------------------------------------------
class _LoopThread:
    """PyClaw's async clients stay valid for the life of one loop, and the widgets call
    this client from arbitrary threads, so all runs happen on a single background loop."""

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
    """True when the 'answer' is really unfinished reasoning (budget ran out before it closed)."""
    return text.lstrip().lower().startswith(("thinking process", "<think>", "</think>"))


def _emitter(on_event: Optional[Callable[[str, dict], None]]) -> Callable[..., None]:
    def emit(kind: str, **payload: Any) -> None:
        if on_event is not None:
            try:
                on_event(kind, payload)
            except Exception:
                pass
    return emit


class LocalLMClient:
    """Compatibility wrapper that routes requests to LM Studio or PyClaw."""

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
        # Both direct HTTP and local PyClaw routes use the CLI's configured
        # OpenAI-compatible backend endpoint and model.
        self.base_url, self.model = _local_connection(base_url, model)
        self.timeout = timeout
        self.max_tokens = max_tokens
        self.temperature = temperature
        self.provider = provider
        self.api_key = api_key or os.environ.get("FREEDA_LOCAL_API_KEY") or "lm-studio"
        self.use_tools = use_tools          # default for chat()/achat() when no route is given
        self.persist = persist              # keep the agent's sessions on disk
        self.agent_timeout = agent_timeout
        self.verbose = verbose              # print [tool] lines like agent.py does

        self._tools: Optional[list] = None
        self._tool_report: tuple = ([], [])  # (left_out, skipped)
        self._tools_lock = threading.Lock()
        self._sessions: dict[str, Any] = {}
        self._session_lock = threading.Lock()
        self._run_lock: Optional[asyncio.Lock] = None  # created on the agent loop
        self._models_checked = 0.0
        self._reasoning_tip_shown = False
        self._direct_history: list[tuple[str, str]] = []
        self._direct_lock = threading.Lock()

    # ------------------------------------------------------------------ logging
    def _log(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)

    # --------------------------------------------------------------- providers
    def _provider_info(self, name: str) -> _Provider:
        if name == "tokenharbor":
            cfg: dict[str, Any] = {}
            path = Path.home() / ".pyclaw" / "pyclaw.json"
            try:
                cfg = json.loads(path.read_text()).get("models", {}).get("providers", {}).get("tokenharbor", {}) or {}
            except (OSError, ValueError):
                pass
            key = os.environ.get("TOKENHARBOR_API_KEY") or cfg.get("apiKey") or ""
            if not key:
                raise APIError(
                    "TokenHarbor isn't configured. Add a 'tokenharbor' provider with an apiKey to "
                    "~/.pyclaw/pyclaw.json (or set TOKENHARBOR_API_KEY)."
                )
            return _Provider(
                "tokenharbor",
                (os.environ.get("TOKENHARBOR_BASE_URL") or cfg.get("baseUrl") or TOKENHARBOR_URL).rstrip("/"),
                key,
                os.environ.get("TOKENHARBOR_MODEL") or cfg.get("model") or TOKENHARBOR_MODEL,
            )
        return _Provider("lmstudio", self.base_url, self.api_key, self.model)

    def _model_config(self, prov: _Provider, max_tokens: Optional[int] = None, agent_mode: bool = False) -> Any:
        """Build the PyClaw ModelConfig the way agent.make_model() does, for one provider."""
        fa = _agent()
        allowed = set(fa.model_fields())
        values: dict[str, Any] = {
            "provider": self.provider,           # PyClaw speaks the OpenAI protocol to both providers
            "model_id": prov.model,
            "api_key": prov.api_key,
            "base_url": prov.base_url,
            "temperature": self.temperature,
        }
        if agent_mode:
            # agent.py: no token cap unless FREEDA_MAX_TOKENS says so (reasoning needs headroom)
            env_tokens = os.environ.get("FREEDA_MAX_TOKENS")
            limit = int(env_tokens) if env_tokens else max_tokens
        else:
            limit = max_tokens if max_tokens is not None else self.max_tokens
        if limit is not None and (not allowed or "max_tokens" in allowed):
            values["max_tokens"] = limit
        if allowed:  # only fields this installed PyClaw version supports
            values = {k: v for k, v in values.items() if k in allowed}
        env_name = "TOKENHARBOR_MODEL_EXTRA" if prov.name == "tokenharbor" else "FREEDA_MODEL_EXTRA"
        extra = os.environ.get(env_name)  # e.g. {"enable_thinking": false}
        if extra:
            try:
                values.update(json.loads(extra))
            except json.JSONDecodeError as exc:
                raise APIError(f"{env_name} is not valid JSON: {exc}") from exc
        try:
            return fa.ModelConfig(**values)
        except Exception as exc:
            raise APIError(f"invalid ModelConfig {sorted(values)}: {type(exc).__name__}: {exc}") from exc

    def _model_config_for(
        self,
        *,
        provider: str,
        model_id: str,
        api_key: str,
        base_url: str,
        max_tokens: Optional[int],
        agent_mode: bool,
    ) -> Any:
        """Build a ModelConfig from explicit settings, independent of pyclaw.json."""
        fa = _agent()
        allowed = set(fa.model_fields())
        values: dict[str, Any] = {
            "provider": provider,
            "model_id": model_id,
            "api_key": api_key,
            "base_url": base_url,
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
            values = {key: value for key, value in values.items() if key in allowed}
        extra = os.environ.get("FREEDA_MODEL_EXTRA")
        if extra:
            try:
                values.update(json.loads(extra))
            except json.JSONDecodeError as exc:
                raise APIError(f"FREEDA_MODEL_EXTRA is not valid JSON: {exc}") from exc
        try:
            return fa.ModelConfig(**values)
        except Exception as exc:
            raise APIError(
                f"invalid ModelConfig {sorted(values)}: {type(exc).__name__}: {exc}"
            ) from exc

    # ------------------------------------------------------------------- models
    def list_models(self) -> list[dict[str, Any]]:
        """Return models advertised by the configured local server."""
        request = urllib.request.Request(
            f"{self.base_url}/models",
            headers={"Accept": "application/json"},
        )
        try:
            with urllib.request.urlopen(request, timeout=min(self.timeout, 10)) as response:
                data = json.loads(response.read().decode("utf-8"))
        except urllib.error.HTTPError as exc:
            detail = exc.read().decode("utf-8", errors="replace")[:500]
            raise APIError(f"Local model server HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, json.JSONDecodeError) as exc:
            raise APIError(
                f"Could not reach the local model server at {self.base_url}. "
                "Start the backend configured in freeda.config.json."
            ) from exc

        models = data.get("data", [])
        if not isinstance(models, list):
            raise APIError(f"Unexpected local server /models response: {data!r}")
        return models

    def _resolve_model(self) -> str:
        # Checked at most once a minute: requests run many times per session.
        if time.monotonic() - self._models_checked < 60:
            return self.model
        models = self.list_models()
        available = [
            str(item.get("id", ""))
            for item in models
            if isinstance(item, dict) and item.get("id")
        ]
        if not available:
            raise APIError("The configured local server returned no models at /v1/models.")
        self._models_checked = time.monotonic()
        if self.model not in available:
            # Some servers advertise a different ID format; keep the configured alias.
            print(
                f"[Local model server] Configured model {self.model!r} is not an exact match "
                f"for advertised IDs {available!r}; keeping the configured ID."
            )
        return self.model

    # -------------------------------------------------------------------- tools
    def get_tools(self) -> list:
        """Every tool agent.py would load (discovered once, on first use)."""
        with self._tools_lock:
            if self._tools is None:
                fa = _agent()
                found, modules, skipped = fa.discover_tools()
                tools, left_out = fa.select_tools(found, modules)
                self._tools, self._tool_report = tools, (left_out, skipped)
                self._log(f"[freeda] {len(tools)} tools: {[t.name for t in tools]}")
                if left_out:
                    self._log("[freeda] opt-in (set FREEDA_ALLOW): "
                              + ", ".join(f"{n} ({m})" for n, m in left_out))
                for what, why in skipped:
                    self._log(f"[freeda] not loaded: {what} - {why}")
            return list(self._tools)

    def reload_tools(self) -> list:
        """Re-run discovery (e.g. after changing FREEDA_ALLOW in os.environ)."""
        with self._tools_lock:
            self._tools = None
        return self.get_tools()

    def describe_tools(self) -> list[dict[str, str]]:
        fa = _agent()
        return [{"name": t.name, "description": fa._describe(t, 200)} for t in self.get_tools()]

    def _get_session(self, provider: str) -> Any:
        """Persistent PyClaw session, one file per provider."""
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
            # Support text parts from OpenAI-style multimodal message arrays.
            return "\n".join(
                str(part.get("text", ""))
                for part in content
                if isinstance(part, dict) and part.get("type") in {"text", "input_text"}
            )
        return content if isinstance(content, str) else str(content)

    @classmethod
    def _split_messages(
        cls,
        messages: list[dict[str, Any]],
    ) -> tuple[str | None, str]:
        """Convert OpenAI-style messages into PyClaw's prompt + system prompt."""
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

    # ------------------------------------------------------------ PyClaw: one run
    async def _drain(
        self,
        *,
        prompt: str,
        session: Any,
        model_config: Any,
        system_prompt: Optional[str],
        tools: list,
        max_turns: Optional[int],
        on_event: Optional[Callable[[str, dict], None]],
    ) -> dict[str, Any]:
        """Run the agent once and collect the visible answer (agent.py's event handling, no printing)."""
        fa = _agent()
        emit = _emitter(on_event)
        filt = fa.ReasoningFilter(hold=(fa.THINK_MODE != "stream"))
        segments: list[str] = []      # visible text of each assistant message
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
                        emit("reasoning", text=delta)                    # the model is still reasoning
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
                    last_error = str(fa._first(event, "error", "message") or fa._short(fa._event_dict(event)))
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
            raise APIError(f"PyClaw request failed ({type(exc).__name__}): {exc}") from exc

        close_segment()
        # The answer is the last assistant message (after any tool calls), not the preambles.
        answer = (segments[-1] if segments else (final_text or "")).strip()
        return {
            "answer": answer,
            "tools": tool_calls,
            "error": last_error,
            "reasoning_seen": filt.reasoning_segments > 0,
        }

    async def _run_opencode(
        self,
        messages: list[dict[str, Any]],
        use_tools: bool,
        on_event: Optional[Callable[[str, dict], None]],
    ) -> dict[str, Any]:
        """Delegate to agent.chat() for the opencode provider.

        agent.chat() detects the opencode model_id and runs `opencode run` as a
        subprocess. The PyClaw session is *not* used here; OpenCode has its own.
        """
        fa = _agent()
        caller_system, flat_prompt = self._split_messages(messages)
        user_text = self._last_user(messages) or flat_prompt

        # A fresh in-memory session is passed only because agent.chat() expects one;
        # the opencode branch ignores it.
        session = fa.SessionManager.in_memory()
        model_config = self._model_config(self._provider_info("lmstudio"), agent_mode=use_tools)
        tools = self.get_tools() if use_tools else []

        answer = await fa.chat(
            prompt=user_text,
            session=session,
            tools=tools,
            model=model_config,
            debug=False,
        )

        if on_event is not None and answer:
            try:
                on_event("text", {"text": answer})
            except Exception:
                pass

        return {
            "id": "",
            "object": "chat.completion",
            "model": f"opencode/{self.model}",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": answer or ""},
                    "finish_reason": "stop",
                }
            ],
            "usage": None,
            "tools_used": [],
            "route": "opencode",
            "provider": "opencode",
        }

    async def _run_pyclaw(
        self,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int],
        plan: Route,
        on_event: Optional[Callable[[str, dict], None]],
    ) -> dict[str, Any]:
        fa = _agent()
        loop = asyncio.get_running_loop()
        # Lean one-shot jobs (news summaries/chat_no_think) are always local,
        # even when the interactive PyClaw provider is a cloud service.
        prov = self._provider_info("lmstudio") if plan.lean else self._provider_info(plan.provider)
        if prov.name == "lmstudio":
            await loop.run_in_executor(None, self._resolve_model)    # blocking HTTP, keep it off the loop
        caller_system, flat_prompt = self._split_messages(messages)
        user_text = self._last_user(messages) or flat_prompt
        persistent = not plan.lean

        if plan.tools:
            tools = await loop.run_in_executor(None, self.get_tools)  # imports modules on first use
            names = {t.name for t in tools}
            system = fa.build_system_prompt(tools)
            if caller_system:
                system += f"\n## Additional instructions\n{caller_system}\n"
            needed = fa.expects_tool(user_text, names)
            if needed:
                system += fa.WEB_TOOL_HINT
        else:
            tools, needed = [], ""
            system = caller_system if plan.lean else (caller_system or PLAIN_SYSTEM)

        if persistent and self.persist:
            session = self._get_session(prov.name)
            prompt = user_text           # the session already holds the history
        else:
            session = fa.SessionManager.in_memory()
            prompt = flat_prompt
        max_turns = 1 if plan.lean else None

        budget = max_tokens
        attempts = 2 if plan.lean else 1   # never re-run a persistent turn: it would repeat in the session
        result: dict[str, Any] = {}
        for attempt in range(attempts):
            if attempt:
                base = budget if budget is not None else self.max_tokens
                budget = min(max(base * 4, 2048), 8192)
                self._log(f"[freeda] reasoning used the whole token budget; retrying with max_tokens={budget}")
                session = fa.SessionManager.in_memory()
            if plan.lean:
                model_config = self._model_config_for(
                    provider="openai",
                    model_id=os.environ.get("FREEDA_LOCAL_MODEL") or self.model,
                    api_key=os.environ.get("FREEDA_LOCAL_API_KEY") or "lm-studio",
                    base_url=os.environ.get("FREEDA_LOCAL_BASE_URL") or self.base_url,
                    max_tokens=budget,
                    agent_mode=False,
                )
            else:
                model_config = self._model_config(prov, max_tokens=budget, agent_mode=True)
            result = await self._drain(
                prompt=prompt, session=session,
                model_config=model_config,
                system_prompt=system, tools=tools, max_turns=max_turns, on_event=on_event,
            )
            if result["answer"] and not _is_reasoning_leak(result["answer"]):
                break

        answer = result["answer"]
        self._check_answer(answer, result["error"])

        if needed and not result["tools"]:
            self._log(f"[hint] that looked like a {needed} request but the model answered without "
                      "calling any tool. Reasoning usually eats the token budget first.")
        self._reasoning_tip(result["reasoning_seen"])
        return self._payload(answer, plan, prov, result["tools"], getattr(session, "session_id", ""))

    # -------------------------------------------------------- direct (no PyClaw)
    def _stream_completion(
        self,
        messages: list[dict[str, str]],
        max_tokens: int,
        emit: Callable[..., None],
    ) -> tuple[str, bool]:
        """One streamed /chat/completions call to the configured local server."""
        fa = _agent()
        body = json.dumps({
            "model": self.model,
            "messages": messages,
            "temperature": self.temperature,
            "max_tokens": max_tokens,
            "stream": True,
        }).encode()
        request = urllib.request.Request(
            f"{self.base_url}/chat/completions",
            data=body,
            headers={"Content-Type": "application/json", "Authorization": f"Bearer {self.api_key}"},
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
                    if reasoning:                      # LM Studio can split reasoning into its own field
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
            detail = exc.read().decode("utf-8", errors="replace")[:400]
            raise APIError(f"Local model server HTTP {exc.code}: {detail}") from exc
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            raise APIError(
                f"Could not reach the local model server at {self.base_url}. "
                "Start the backend configured in freeda.config.json."
            ) from exc
        answer += filt.end_segment()
        return answer.strip(), field_reasoning or filt.reasoning_segments > 0

    def _run_direct(
        self,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int],
        on_event: Optional[Callable[[str, dict], None]],
    ) -> dict[str, Any]:
        """Plain Qwen on LM Studio: no PyClaw, no tools, a few turns of in-memory history."""
        emit = _emitter(on_event)
        self._resolve_model()
        caller_system, flat_prompt = self._split_messages(messages)
        user_text = self._last_user(messages) or flat_prompt
        with self._direct_lock:
            history = list(self._direct_history)
        convo: list[dict[str, str]] = [{"role": "system", "content": caller_system or PLAIN_SYSTEM}]
        for question, reply in history:
            convo += [{"role": "user", "content": question}, {"role": "assistant", "content": reply}]
        convo.append({"role": "user", "content": user_text})

        budget = max_tokens if max_tokens is not None else DIRECT_MAX_TOKENS
        answer, seen = "", False
        for attempt in range(2):
            if attempt:
                budget = min(max(budget * 2, 4096), 8192)
                self._log(f"[freeda] reasoning used the whole token budget; retrying with max_tokens={budget}")
            answer, seen = self._stream_completion(convo, budget, emit)
            if answer and not _is_reasoning_leak(answer):
                break
        self._check_answer(answer, None)
        self._reasoning_tip(seen)

        with self._direct_lock:
            self._direct_history.append((user_text, answer))
            del self._direct_history[:-DIRECT_HISTORY_TURNS]
        return self._payload(answer, ROUTES["direct"], self._provider_info("lmstudio"), [], "")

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
                "The model's reasoning used its whole token budget before it answered. "
                "Turn thinking off in LM Studio and set FREEDA_THINK_MODE=stream, "
                "or raise FREEDA_MAX_TOKENS."
            )
        raise APIError(
            "The model returned no assistant text. Run agent.py with FREEDA_DEBUG=1 "
            "to inspect the event payloads."
        )

    def _reasoning_tip(self, seen: bool) -> None:
        if seen and not self._reasoning_tip_shown:
            self._reasoning_tip_shown = True
            self._log("[tip] the model is reasoning before every reply. Turning thinking off in "
                      "LM Studio (then FREEDA_THINK_MODE=stream) makes replies faster and more reliable.")

    def _payload(self, answer: str, plan: Route, prov: _Provider, tools_used: list, session_id: str) -> dict[str, Any]:
        return {
            "id": session_id,
            "object": "chat.completion",
            "model": f"{prov.name}/{prov.model}",
            "choices": [
                {
                    "index": 0,
                    "message": {"role": "assistant", "content": answer},
                    "finish_reason": "stop",
                }
            ],
            "usage": None,
            "tools_used": tools_used,
            "route": plan.name,
            "provider": prov.name,
        }

    def _plan(self, route: Optional[str], use_tools: Optional[bool]) -> Route:
        if route:
            try:
                return ROUTES[route]
            except KeyError:
                raise APIError(f"unknown route {route!r}; choose from {sorted(ROUTES)}") from None
        tools_on = self.use_tools if use_tools is None else use_tools
        return _AGENT_ROUTE if tools_on else _LEAN_ROUTE

    def _timeout_for(self, plan: Route) -> float:
        return self.agent_timeout if (plan.engine == "pyclaw" and not plan.lean) else self.timeout

    async def _run_chat(
        self,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int],
        plan: Route,
        on_event: Optional[Callable[[str, dict], None]],
    ) -> dict[str, Any]:
        emit = _emitter(on_event)
        # Preserve agent.py OpenCode handling for routes that resolve to that provider.
        if plan.engine == "pyclaw":
            fa = _agent()
            model_config = self._model_config(self._provider_info(plan.provider), agent_mode=plan.tools)
            if fa._is_opencode(model_config):
                emit("route", label="OpenCode", route="opencode")
                return await self._run_opencode(messages, plan.tools, on_event)
        emit("route", label=plan.label, route=plan.name)
        if plan.engine == "direct":
            return await asyncio.get_running_loop().run_in_executor(
                None, self._run_direct, messages, max_tokens, on_event
            )
        return await self._run_pyclaw(messages, max_tokens, plan, on_event)

    async def _guarded(
        self,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int],
        plan: Route,
        on_event: Optional[Callable[[str, dict], None]],
    ) -> dict[str, Any]:
        if plan.engine == "pyclaw" and not plan.lean and self.persist:
            # One persistent agent turn at a time: they write to session files.
            if self._run_lock is None:
                self._run_lock = asyncio.Lock()
            async with self._run_lock:
                return await self._run_chat(messages, max_tokens, plan, on_event)
        return await self._run_chat(messages, max_tokens, plan, on_event)

    # --------------------------------------------------------------- public API
    async def achat(
        self,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int] = None,
        use_tools: Optional[bool] = None,
        on_event: Optional[Callable[[str, dict], None]] = None,
        route: Optional[str] = None,
    ) -> dict[str, Any]:
        """Asynchronous chat. Runs on the client's own loop, so it works from any caller loop."""
        plan = self._plan(route, use_tools)
        future = asyncio.run_coroutine_threadsafe(
            self._guarded(messages, max_tokens, plan, on_event), _LoopThread.get().loop
        )
        timeout = self._timeout_for(plan)
        try:
            return await asyncio.wait_for(asyncio.wrap_future(future), timeout=timeout)
        except asyncio.TimeoutError as exc:
            future.cancel()
            raise APIError(f"request timed out after {timeout:.0f}s") from exc

    def chat(
        self,
        messages: list[dict[str, Any]],
        max_tokens: Optional[int] = None,
        use_tools: Optional[bool] = None,
        on_event: Optional[Callable[[str, dict], None]] = None,
        route: Optional[str] = None,
    ) -> dict[str, Any]:
        """Synchronous chat for the widgets. Pass route= to pick direct / brain / work / brain+work;
        without it this is the full local agent (tools + session).

        Safe from any thread, including one with a running event loop.
        """
        plan = self._plan(route, use_tools)
        loop_thread = _LoopThread.get()
        if threading.current_thread() is loop_thread.thread:
            raise APIError("chat() was called from the agent loop itself; use `await client.achat(...)`.")
        future = asyncio.run_coroutine_threadsafe(
            self._guarded(messages, max_tokens, plan, on_event), loop_thread.loop
        )
        timeout = self._timeout_for(plan)
        try:
            return future.result(timeout)
        except concurrent.futures.TimeoutError as exc:
            future.cancel()
            raise APIError(f"request timed out after {timeout:.0f}s") from exc

    def chat_no_think(
        self,
        messages: list[dict[str, Any]],
        max_tokens: int = 200,
    ) -> dict[str, Any]:
        """Lean one-shot path (no tools, no shared session) for quick jobs like summaries.

        Always uses the local LM Studio model, and if reasoning uses up max_tokens the
        call is retried once with a larger budget instead of failing.
        """
        return self.chat(messages, max_tokens=max_tokens, use_tools=False)

    @staticmethod
    def _message_content(message: dict[str, Any]) -> str:
        content = message.get("content", "")
        if isinstance(content, str):
            return content.strip()
        return str(content).strip()

    def summarize(self, title: str, excerpt: str) -> str:
        messages = [
            {
                "role": "system",
                "content": (
                    "You are a careful technology-news editor. Summarize only what "
                    "the supplied title and excerpt support. Do not invent facts. "
                    "Write two concise sentences, or one if the excerpt is too short."
                ),
            },
            {
                "role": "user",
                "content": f"Article title: {title}\n\nArticle excerpt: {excerpt[:3500]}",
            },
        ]
        result = self.chat(messages, use_tools=False)
        return self._message_content(result["choices"][0]["message"])
