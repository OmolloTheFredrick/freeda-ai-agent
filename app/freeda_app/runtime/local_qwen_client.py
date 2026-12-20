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
do not burn cloud credits and are never hijacked by code mode. They are also
*ephemeral*: widget and summariser work runs in a throwaway in-memory session,
so it never lands in the user's chat transcript.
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
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Optional

from freeda_app.runtime import prompts
from freeda_app.runtime import context as ctx
import freeda_core.access as access
import freeda_core.policy as policy
from freeda_app.runtime.context_utils import context_info, estimate_tokens as _estimate_tokens
from freeda_app.runtime.context_utils import tokens_per_second
from freeda_app.runtime import usage_metrics

try:  # pragma: no cover - import guard
    from openai import RateLimitError  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    class RateLimitError(Exception):  # type: ignore
        """Placeholder used when the OpenAI SDK is unavailable."""

logger = logging.getLogger("freeda.api")








DEFAULT_MAX_TOKENS = 1500
DEFAULT_TIMEOUT = 180.0
DEFAULT_AGENT_TIMEOUT = 300.0
DIRECT_MAX_TOKENS = 4096
DIRECT_HISTORY_TURNS = 6
TOKENHARBOR_URL = "https://tokenharbor.ai/v1"
TOKENHARBOR_MODEL = "deepseek-v4.1-flash:free"
OPENCODE_TIMEOUT = float(os.environ.get("FREEDA_OPENCODE_TIMEOUT", "600"))
#: A code turn that times out is finished off automatically: the same backend
#: session is asked to carry on instead of the turn dying with a timeout error.
TIMEOUT_RETRIES = max(0, int(os.environ.get(
    "FREEDA_TIMEOUT_RETRIES",
    os.environ.get("FREEDA_CODE_TIMEOUT_RETRIES",
                 os.environ.get("FREEDA_OPENCODE_RETRIES", "1")))))
# Backwards-compatible names for existing configuration and integrations.
CODE_TIMEOUT_RETRIES = TIMEOUT_RETRIES
OPENCODE_RETRIES = TIMEOUT_RETRIES
# Sent into a persistent code session after a timeout. The original request
# and any work already done remain in that session.
CODE_CONTINUE = (
    "Your previous attempt at my last request was cut off by a timeout. Carry "
    "on from exactly where you stopped, using the work already done in this "
    "session; don't repeat finished steps."
)
#: Turns before code mode starts a fresh OpenCode session (0 = never).
OPENCODE_SESSION_TURNS = int(os.environ.get("FREEDA_OPENCODE_SESSION_TURNS", "25"))
#: Stored bytes at which a saved OpenCode session is rotated before the provider
#: rejects it as too large (0 = rotate only after a 413). OpenCode replays the
#: whole session every turn, and TokenHarbor's free cap is 4 MB per request, so
#: this leaves headroom for the system prompt and tools.
OPENCODE_SESSION_MAX_BYTES = int(
    os.environ.get("FREEDA_OPENCODE_SESSION_MAX_BYTES", "3500000"))
#: Token budget for a resumed transcript's live context.  Older messages stay
#: on disk; they are just not sent to the model (and would blow a local window).
RESUME_TOKEN_BUDGET = int(os.environ.get("FREEDA_RESUME_TOKENS", "24000"))
# Sent to the next brain candidate when the previous one failed mid-turn after
# doing work (tool calls, an OpenCode session), so it resumes instead of redoing.
FAILOVER_CONTINUE = (
    "The previous model hit its limit before finishing my last request. Continue "
    "from where it stopped, using the results above; don't repeat finished steps."
)

# OpenCode's idle watchdog stops a turn that produced nothing for
# FREEDA_OPENCODE_IDLE_TIMEOUT seconds and reports it this way (agent.py). It
# only ever fires while no tool is running, so it means the provider went
# quiet instead of answering — the shape a throttled or dry key takes when it
# stalls rather than returning 429. Distinct from OPENCODE_TIMEOUT, the overall
# cap a long turn with a running tool hits, which really is the request.
OPENCODE_IDLE_STALL = "no output for"








PLAIN_SYSTEM = prompts.get("assistant.plain")

OPENCODE_SYSTEM = prompts.get("code.opencode")












from freeda_app.runtime.lqc_util import _install_pyclaw_no_think as _install_no_think_init
_install_no_think_init()





# The "who you are talking to" blocks, keyed by role. ``{name}``, ``{where}`` and
# ``{role}`` are filled in per turn. Moved verbatim out of the if/elif chain so
# the exact wording lives in ``freeda.prompts.json`` (see ``prompts``).
IDENTITY_BLOCKS: dict[str, str] = prompts.values("identity.blocks")




NO_TOOLS_NOTICE = prompts.get("assistant.no_tools")

# Sessions are named from their first prompt; this asks the active model for a
# short label. The call runs through the direct streaming path, so it never
# touches a PyClaw session.
TITLE_SYSTEM = prompts.get("session.title")

# Phase 5: the summariser produces the structured block that compaction stores
# as a segment summary and replays in the hand-over. The shape matches
# freeda_core.compaction.parse_summary and Appendix E.
COMPACT_SYSTEM = prompts.get("session.compact")

# The technology-news summariser behind LocalLMClient.summarize().
NEWS_SUMMARY_SYSTEM = prompts.get("widget.news.tech_careful")

# A small local model will happily repeat a stale capability claim from the
# conversation even when the system prompt lists tools (seen with Qwen3.5-9B: a
# session that once answered "no tools available" keeps answering that way, and
# the prompt listing the tools does not override it). When a turn *does* have
# tools, drop prior assistant turns that claimed there were none so the model
# has nothing to anchor on. The on-disk transcript is left intact.
_STALE_NO_TOOL_MARKERS = ("no tools available",)




_IMAGE_REJECTED_RE = re.compile(
    r"image|vision|multi-?modal|modalit|valid string|expected .*string|content.*must be a string",
    re.I)
IMAGES_UNSEEN_NOTE = ("\n\n(The attached images could not be shown to this model, which cannot "
                      "see images. Say so if the answer depends on them.)")











_FAKE_TOOL_CALL_RE = re.compile(
    r"<(?:(?:dots_)?function_call|(?:dots_)?tool_call|invoke)\b.*?</(?:(?:dots_)?function_call|(?:dots_)?tool_call|invoke)>",
    re.DOTALL | re.IGNORECASE,
)






# Words that show the model already understood a tool failed. Small local models
# happily announce success after an error, so when the reply says nothing about
# it we append the notice ourselves rather than let the claim stand.
_FAILURE_WORDS = ("fail", "error", "couldn't", "could not", "cannot", "can't",
                  "unable", "didn't", "did not", "unsuccessful", "no luck")






class APIError(RuntimeError):
    """Raised when the model server, TokenHarbor, OpenCode or PyClaw cannot complete a request."""


class LocalBackendError(APIError):
    """A local runner failed; trying a different provider key cannot fix it."""

    provider_retryable = False


class RateLimitAPIError(APIError):
    """A provider throttle, with fields callers can use for backoff or display."""

    def __init__(self, message: str, *, provider: str = "", model: str = "",
                 retry_after: str = "unknown") -> None:
        super().__init__(message)
        self.provider = provider
        self.model = model
        self.retry_after = retry_after


# ---------------------------------------------------------------------------
# pyclaw.json helpers
# ---------------------------------------------------------------------------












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
    brain: str = "base"  # base | think | code — which brain's chain serves this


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






# The desktop and the mobile bridge are separate processes that share one chat
# transcript. The desktop (the "lead") publishes which transcript is active;
# the bridge (a "follower") continues that same file. A file lock keeps their
# turns from interleaving writes.
SHARED_CHAT = Path(os.environ.get("FREEDA_SHARED_CHAT")
                   or (Path.home() / ".freeda" / "shared_chat.json"))
SHARED_CHAT_LOCK = Path(os.environ.get("FREEDA_LOCK_DIR")
                        or (Path.home() / ".freeda" / "locks")) / "chat_turn.lock"


async def _shared_turn_lock(emit: Callable[..., None]) -> Any:
    """Take the cross-process chat-turn lock (an open file), or None if unusable."""
    import fcntl
    try:
        SHARED_CHAT_LOCK.parent.mkdir(parents=True, exist_ok=True)
        fh = open(SHARED_CHAT_LOCK, "a+")
    except OSError:
        return None
    told = False
    while True:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return fh
        except BlockingIOError:
            if not told:
                told = True
                emit("notice", tone="info", icon="lock",
                     label="Waiting for Freeda on another device",
                     detail="Freeda is answering on another device; this turn starts when it finishes.")
            await asyncio.sleep(0.25)
        except OSError:
            fh.close()
            return None
























# ---------------------------------------------------------------------------
# Client
# ---------------------------------------------------------------------------


def _leaf_chat():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_chat")


def _leaf_direct():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_direct")


def _leaf_drain():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_drain")


def _leaf_memory():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_memory")


def _leaf_providers():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_providers")


def _leaf_pyclaw():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_pyclaw")


def _leaf_sessions():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_sessions")


def _leaf_summarize():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_summarize")


def _leaf_timeout():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_timeout")


def _leaf_tools():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_tools")


def _leaf():
    import importlib
    return importlib.import_module("freeda_app.runtime.lqc_chat")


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
        self._tools_mode: Optional[set[str]] = None
        self._active_modes: set[str] = {"chat"}
        self._turn_modes: set[str] = {"chat"}
        self._turn_principal: Any = access.OWNER_LOCAL
        # Consecutive recent turns that ended with a failed tool call; the
        # router reads it to escalate a mode that declares an ``escalate_to``
        # tier. Inert unless such a tier is configured.
        self._consecutive_tool_failures = 0
        # The current turn's user text, so the model note names the same tier
        # the router actually chose (matters only when a downgrade is enabled).
        self._last_turn_text = ""
        self._discovered: Optional[tuple] = None
        self._tool_report: tuple = ([], [])
        self._tools_lock = threading.Lock()
        self._sessions: dict[str, Any] = {}
        self._session_lock = threading.Lock()
        # Set by resume_session(): the transcript to continue instead of the
        # provider's live file.  Cleared by reset_session().
        self._resumed: Optional[Path] = None
        # The live transcript key, fixed by the conversation's first turn so a
        # brain failover to another provider keeps appending to the same file.
        self._live_key: Optional[str] = None
        # Per-turn failover state shared by _run_chat and the runners: whether
        # the next candidate should continue the failed attempt's work.
        self._failover: dict[str, Any] = {}
        self._run_lock: Optional[asyncio.Lock] = None
        # "lead" publishes the active transcript (desktop); "follow" continues
        # whatever the lead published (mobile bridge).
        self.share_role = "lead"
        # A follower stops tracking the lead once it opens its own chat.
        self.follow_lead = True
        self._shared_seen: Optional[tuple[str, int]] = None
        self._models_checked = 0.0
        self._models_checked_name = ""
        self._reasoning_tip_shown = False
        # Set by the fallback loop in _run_chat() so provider resolution uses
        # the candidate currently being tried (instead of re-reading the chain
        # head from disk on every call).
        self._forced_provider: Optional[_Provider] = None
        self._direct_history: list[tuple[str, str]] = []
        self._direct_usage: Optional[dict[str, Any]] = None
        #: Tag for the usage ledger; the IDE/terminal set their own.
        self.usage_source = "freeda"
        self.last_usage_session = ""
        self.last_usage_source = "freeda"
        self._direct_lock = threading.Lock()
        # The user turn currently in flight, so Stop can really cancel it
        # (and kill any child process the turn started) instead of only
        # hiding its output.
        self._inflight: Optional[concurrent.futures.Future] = None
        self._abort = threading.Event()
        self._timeout_resume: Optional[dict[str, Any]] = None
        self._timeout_streamed: list[str] = []
        self._timeout_stream_lock = threading.Lock()
        self._current_turn_provider: Optional[_Provider] = None
        self._current_turn_session: Any = None
        self._current_turn_prompt = ""
        #: Set by a timed-out code turn so the next attempt continues in the
        #: same backend session instead of starting over.
        self._code_resume: Optional[dict[str, Any]] = None
        #: What the in-flight code turn already streamed, so a continuation can
        #: keep the text the user saw.
        self._code_session = ""
        self._code_streamed: list[str] = []
        #: The in-flight code turn's structured blocks (text/reasoning/tool), so
        #: a timeout continuation keeps its narration parts apart instead of
        #: flat-joining every streamed delta into one run-on text block.
        self._code_blocks: list[dict[str, Any]] = []
        #: Set when the code backend reports its final step ended, so a late
        #: outer timeout never continues a turn whose answer already stands
        #: (incident 004).
        self._code_final = False
        self._code_user_record = ""
        #: Whether this turn's request is already in the conversation log, so
        #: an automatic continuation does not record it twice.
        self._code_user_recorded = False
        #: The conversation this turn's code work belongs to, pinned at turn
        #: start so a timeout retry logs to the conversation the turn began in
        #: even if another surface changes the current one mid-turn.
        self._code_turn_conv = ""

    def abort(self, *args, **kwargs): return _leaf_chat().abort(self, *args, **kwargs)
    # ------------------------------------------------------------------ logging
    def _log(self, *args, **kwargs): return _leaf_chat()._log(self, *args, **kwargs)
    # ----------------------------------------------------------- active provider
    def _active_provider(self, *args, **kwargs): return _leaf_providers()._active_provider(self, *args, **kwargs)
    def _brain_candidate(self, *args, **kwargs): return _leaf_providers()._brain_candidate(self, *args, **kwargs)
    def _candidate_provider(self, *args, **kwargs): return _leaf_providers()._candidate_provider(self, *args, **kwargs)
    def _brain_provider(self, *args, **kwargs): return _leaf_providers()._brain_provider(self, *args, **kwargs)
    def _tokenharbor_provider(self, *args, **kwargs): return _leaf_providers()._tokenharbor_provider(self, *args, **kwargs)
    def _opencode_provider(self, *args, **kwargs): return _leaf_providers()._opencode_provider(self, *args, **kwargs)
    def _provider_for_route(self, *args, **kwargs): return _leaf_providers()._provider_for_route(self, *args, **kwargs)
    def _is_opencode(self, *args, **kwargs): return _leaf_providers()._is_opencode(self, *args, **kwargs)
    # ------------------------------------------------------------- model config
    def _model_config(self, *args, **kwargs): return _leaf_providers()._model_config(self, *args, **kwargs)
    # ------------------------------------------------------------------- models
    def list_models(self, *args, **kwargs): return _leaf_providers().list_models(self, *args, **kwargs)
    def _resolve_model(self, *args, **kwargs): return _leaf_providers()._resolve_model(self, *args, **kwargs)
    # -------------------------------------------------------------------- tools
    @staticmethod
    def _dominant_mode(*args, **kwargs): return _leaf_tools()._dominant_mode(*args, **kwargs)
    def get_tools(self, *args, **kwargs): return _leaf_tools().get_tools(self, *args, **kwargs)
    def tools_for_modes(self, *args, **kwargs): return _leaf_tools().tools_for_modes(self, *args, **kwargs)
    def reload_tools(self, *args, **kwargs): return _leaf_tools().reload_tools(self, *args, **kwargs)
    def describe_tools(self, *args, **kwargs): return _leaf_tools().describe_tools(self, *args, **kwargs)
    def _isolated_principal(self, *args, **kwargs): return _leaf_sessions()._isolated_principal(self, *args, **kwargs)
    def _get_session(self, *args, **kwargs): return _leaf_sessions()._get_session(self, *args, **kwargs)
    def active_session_path(self, *args, **kwargs): return _leaf_sessions().active_session_path(self, *args, **kwargs)
    def resume_session(self, *args, **kwargs): return _leaf_sessions().resume_session(self, *args, **kwargs)
    # ------------------------------------------------- shared transcript
    def _active_size(self, *args, **kwargs): return _leaf_sessions()._active_size(self, *args, **kwargs)
    def _mark_shared_seen(self, *args, **kwargs): return _leaf_sessions()._mark_shared_seen(self, *args, **kwargs)
    def publish_shared_chat(self, *args, **kwargs): return _leaf_sessions().publish_shared_chat(self, *args, **kwargs)
    def sync_shared_chat(self, *args, **kwargs): return _leaf_sessions().sync_shared_chat(self, *args, **kwargs)
    def unpin_resumed(self, *args, **kwargs): return _leaf_sessions().unpin_resumed(self, *args, **kwargs)
    def has_resumed_session(self, *args, **kwargs): return _leaf_sessions().has_resumed_session(self, *args, **kwargs)
    def forget_session_file(self, *args, **kwargs): return _leaf_sessions().forget_session_file(self, *args, **kwargs)
    def discard_session_cache(self, *args, **kwargs): return _leaf_sessions().discard_session_cache(self, *args, **kwargs)
    def reset_session(self, *args, **kwargs): return _leaf_sessions().reset_session(self, *args, **kwargs)
    # ----------------------------------------------------------------- messages
    @staticmethod
    def _text_of(*args, **kwargs): return _leaf_tools()._text_of(*args, **kwargs)
    def _turn_modes_now(self, *args, **kwargs): return _leaf_tools()._turn_modes_now(self, *args, **kwargs)
    def _brain_name(self, *args, **kwargs): return _leaf_tools()._brain_name(self, *args, **kwargs)
    def _surface_note(self, *args, **kwargs): return _leaf_tools()._surface_note(self, *args, **kwargs)
    def _mode_note(self, *args, **kwargs): return _leaf_tools()._mode_note(self, *args, **kwargs)
    def _noted(self, *args, **kwargs): return _leaf_tools()._noted(self, *args, **kwargs)
    def _split_messages(self, *args, **kwargs): return _leaf_tools()._split_messages(self, *args, **kwargs)
    def _last_user(self, *args, **kwargs): return _leaf_tools()._last_user(self, *args, **kwargs)
    # ---------------------------------------------------------- PyClaw one turn
    async def _drain_with_images(self, *args, **kwargs): return await _leaf_drain()._drain_with_images(self, *args, **kwargs)
    async def _drain(self, *args, **kwargs): return await _leaf_drain()._drain(self, *args, **kwargs)
    # ------------------------------------------------------------- OpenCode path
    def _code_conversation(self, *args, **kwargs): return _leaf_drain()._code_conversation(self, *args, **kwargs)
    def _resolve_code_conversation(self, *args, **kwargs): return _leaf_drain()._resolve_code_conversation(self, *args, **kwargs)
    async def _run_code(self, *args, **kwargs): return await _leaf_drain()._run_code(self, *args, **kwargs)
    # --------------------------------------------------------------- PyClaw turn
    async def _run_pyclaw(self, *args, **kwargs): return await _leaf_pyclaw()._run_pyclaw(self, *args, **kwargs)
    def _remember_context(self, *args, **kwargs): return _leaf_memory()._remember_context(self, *args, **kwargs)
    def _extract_after_turn(self, *args, **kwargs): return _leaf_memory()._extract_after_turn(self, *args, **kwargs)
    def _apply_turn_blocks(self, *args, **kwargs): return _leaf_memory()._apply_turn_blocks(self, *args, **kwargs)
    # --------------------------------------------------- direct (no PyClaw loop)
    def _stream_completion(self, *args, **kwargs): return _leaf_direct()._stream_completion(self, *args, **kwargs)
    def _run_direct(self, *args, **kwargs): return _leaf_direct()._run_direct(self, *args, **kwargs)
    def _record_usage(self, *args, **kwargs): return _leaf_direct()._record_usage(self, *args, **kwargs)
    def clear_direct_history(self, *args, **kwargs): return _leaf_direct().clear_direct_history(self, *args, **kwargs)
    # ------------------------------------------------------------------- shared
    def _check_answer(self, *args, **kwargs): return _leaf_direct()._check_answer(self, *args, **kwargs)
    @staticmethod
    def _save_prompt_details(*args, **kwargs): return _leaf_direct()._save_prompt_details(*args, **kwargs)
    @staticmethod
    def _save_reasoning(*args, **kwargs): return _leaf_direct()._save_reasoning(*args, **kwargs)
    def _reasoning_tip(self, *args, **kwargs): return _leaf_direct()._reasoning_tip(self, *args, **kwargs)
    def _payload(self, *args, **kwargs): return _leaf_direct()._payload(self, *args, **kwargs)
    def _route_brain(self, *args, **kwargs): return _leaf_direct()._route_brain(self, *args, **kwargs)
    def _note_tool_failures(self, *args, **kwargs): return _leaf_chat()._note_tool_failures(self, *args, **kwargs)
    def _resolve(self, *args, **kwargs): return _leaf_chat()._resolve(self, *args, **kwargs)
    def _timeout_for(self, *args, **kwargs): return _leaf_timeout()._timeout_for(self, *args, **kwargs)
    def _code_retries(self, *args, **kwargs): return _leaf_timeout()._code_retries(self, *args, **kwargs)
    def _timeout_retries(self, *args, **kwargs): return _leaf_timeout()._timeout_retries(self, *args, **kwargs)
    def _track_timeout_events(self, *args, **kwargs): return _leaf_timeout()._track_timeout_events(self, *args, **kwargs)
    @staticmethod
    def _timeout_continuation(*args, **kwargs): return _leaf_timeout()._timeout_continuation(*args, **kwargs)
    def _queue_timeout_resume(self, *args, **kwargs): return _leaf_timeout()._queue_timeout_resume(self, *args, **kwargs)
    def _queue_resume(self, *args, **kwargs): return _leaf_timeout()._queue_resume(self, *args, **kwargs)
    def _is_timeout_failure(self, *args, **kwargs): return _leaf_timeout()._is_timeout_failure(self, *args, **kwargs)
    def _prime_native_code_tools(self, *args, **kwargs): return _leaf_timeout()._prime_native_code_tools(self, *args, **kwargs)
    def _begin_code_turn(self, *args, **kwargs): return _leaf_timeout()._begin_code_turn(self, *args, **kwargs)
    @staticmethod
    def _code_continuation(*args, **kwargs): return _leaf_timeout()._code_continuation(*args, **kwargs)
    def _code_emit(self, *args, **kwargs): return _leaf_timeout()._code_emit(self, *args, **kwargs)
    def _queue_code_resume(self, *args, **kwargs): return _leaf_timeout()._queue_code_resume(self, *args, **kwargs)
    def _streamed_code_result(self, *args, **kwargs): return _leaf_timeout()._streamed_code_result(self, *args, **kwargs)
    async def _run_chat(self, *args, **kwargs): return await _leaf_chat()._run_chat(self, *args, **kwargs)
    async def _run_chat_once(self, *args, **kwargs): return await _leaf_chat()._run_chat_once(self, *args, **kwargs)
    async def _guarded(self, *args, **kwargs): return await _leaf_chat()._guarded(self, *args, **kwargs)
    async def _guarded_body(self, *args, **kwargs): return await _leaf_chat()._guarded_body(self, *args, **kwargs)
    # --------------------------------------------------------------- public API
    async def achat(self, *args, **kwargs): return await _leaf_chat().achat(self, *args, **kwargs)
    def chat(self, *args, **kwargs): return _leaf().chat(self, *args, **kwargs)
    def chat_no_think(self, *args, **kwargs): return _leaf_chat().chat_no_think(self, *args, **kwargs)
    def summarize_title(self, *args, **kwargs): return _leaf_summarize().summarize_title(self, *args, **kwargs)
    def summarize_segment(self, *args, **kwargs): return _leaf_summarize().summarize_segment(self, *args, **kwargs)

    def _maybe_title(self, *args, **kwargs): return _leaf_summarize()._maybe_title(self, *args, **kwargs)
    @staticmethod
    def _message_content(*args, **kwargs): return _leaf_summarize()._message_content(*args, **kwargs)
    def summarize(self, *args, **kwargs): return _leaf_summarize().summarize(self, *args, **kwargs)
# Re-exported lazily (PEP 562): leaf modules reach constants and state back
# here — top-level imports would circularly break a direct leaf import.
_LEAF_NAMES = {'_account_free_cap': 'freeda_app.runtime.lqc_util', '_active_provider_from_config': 'freeda_app.runtime.lqc_util', '_agent': 'freeda_app.runtime.lqc_util', '_code_label': 'freeda_app.runtime.lqc_util', '_code_native': 'freeda_app.runtime.lqc_util', '_identity_block': 'freeda_app.runtime.lqc_util', '_install_pyclaw_no_think': 'freeda_app.runtime.lqc_util', '_is_idle_stall': 'freeda_app.runtime.lqc_util', '_is_reasoning_leak': 'freeda_app.runtime.lqc_util', '_known_dry': 'freeda_app.runtime.lqc_util', '_load_brains': 'freeda_app.runtime.lqc_util', '_load_cost': 'freeda_app.runtime.lqc_util', '_load_router': 'freeda_app.runtime.lqc_util', '_local_endpoint': 'freeda_app.runtime.lqc_util', '_model_note': 'freeda_app.runtime.lqc_util', '_no_think_body': 'freeda_app.runtime.lqc_util', '_opencode_config_path': 'freeda_app.runtime.lqc_util', '_opencode_model_from_config': 'freeda_app.runtime.lqc_util', '_opencode_model_from_env_file': 'freeda_app.runtime.lqc_util', '_principal_session_key': 'freeda_app.runtime.lqc_util', '_pyclaw_config': 'freeda_app.runtime.lqc_util', '_thinking_enabled': 'freeda_app.runtime.lqc_util', '_tokenharbor_config': 'freeda_app.runtime.lqc_util', '_usage_total': 'freeda_app.runtime.lqc_util',
    '_drop_stale_no_tool_claims': 'freeda_app.runtime.lqc_transcript', '_final_answer': 'freeda_app.runtime.lqc_transcript', '_mentions_failure': 'freeda_app.runtime.lqc_transcript', '_strip_fake_tool_calls': 'freeda_app.runtime.lqc_transcript', '_text_only_transcript': 'freeda_app.runtime.lqc_transcript', '_tool_failure_notice': 'freeda_app.runtime.lqc_transcript', '_transcript_mark': 'freeda_app.runtime.lqc_transcript', '_transcript_rewind': 'freeda_app.runtime.lqc_transcript', '_trim_transcript': 'freeda_app.runtime.lqc_transcript', '_vision_prompt': 'freeda_app.runtime.lqc_transcript',
    '_emitter': 'freeda_app.runtime.lqc_ratelimit', '_handle_rate_limit': 'freeda_app.runtime.lqc_ratelimit', '_is_rate_limit_error': 'freeda_app.runtime.lqc_ratelimit', '_lock_owner': 'freeda_app.runtime.lqc_ratelimit', '_rate_limit_error': 'freeda_app.runtime.lqc_ratelimit', '_rate_limit_headers': 'freeda_app.runtime.lqc_ratelimit', '_rate_limit_reset_hint': 'freeda_app.runtime.lqc_ratelimit', '_release_shared_turn_lock': 'freeda_app.runtime.lqc_ratelimit', '_reset_epoch': 'freeda_app.runtime.lqc_ratelimit', '_retry_after_seconds': 'freeda_app.runtime.lqc_ratelimit', '_waiting_notice': 'freeda_app.runtime.lqc_ratelimit', 'reset_turn_taint': 'freeda_app.runtime.lqc_ratelimit'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    import sys
    mod = sys.modules.get(__name__)
    if mod is not None:
        return mod
    g = _facade.__globals__

    class _Shim:
        def __getattr__(self, name):
            if name in g:
                return g[name]
            return g["__getattr__"](name)

    return _Shim()
