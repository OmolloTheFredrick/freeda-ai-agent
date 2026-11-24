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

import context as ctx
import freeda_core.access as access
import freeda_core.policy as policy
from context_utils import context_info, estimate_tokens as _estimate_tokens
from context_utils import tokens_per_second
import usage_metrics

try:  # pragma: no cover - import guard
    from openai import RateLimitError  # type: ignore
except Exception:  # pragma: no cover - optional dependency
    class RateLimitError(Exception):  # type: ignore
        """Placeholder used when the OpenAI SDK is unavailable."""

logger = logging.getLogger("freeda.api")


def _load_brains() -> Any:
    """The workspace ``brains`` module, or None if it cannot be imported.

    Kept lazy and guarded: a missing/broken brains.py must never take the
    client down — callers fall back to the legacy pyclaw.json lookup.
    """
    try:
        import brains  # type: ignore

        return brains
    except Exception:  # noqa: BLE001
        return None


def _load_router() -> Any:
    """The workspace ``router`` module, or None if it cannot be imported.

    Guarded like ``_load_brains``: callers fall back to the plain
    ``context.brain_for_modes`` mapping, so a broken router never breaks a turn.
    """
    try:
        import router  # type: ignore

        return router
    except Exception:  # noqa: BLE001
        return None


def _load_cost() -> Any:
    """The workspace ``cost`` module, or None if it cannot be imported.

    Guarded: an absent/broken cost cap must never take a turn down — the
    caller simply skips the (opt-in) budget check.
    """
    try:
        import cost  # type: ignore

        return cost
    except Exception:  # noqa: BLE001
        return None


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


def _is_idle_stall(exc: BaseException) -> bool:
    """True for the OpenCode idle watchdog, not the overall code timeout."""
    return OPENCODE_IDLE_STALL in str(exc or "").lower()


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


PLAIN_SYSTEM = (
    "You are Freeda, a precise executive assistant. Lead with the answer and "
    "keep routine replies concise. When asked to explain or when a task is "
    "complex, give a useful account of the conclusion, evidence, assumptions, "
    "and key steps. Do not provide private chain-of-thought; summarize the "
    "rationale instead. For questions about current or time-sensitive facts, "
    "such as weather, news, prices, schedules, or current events, use an "
    "available web search tool before answering. If Exa search is available, "
    "call exa_search even when the user does not explicitly ask you to search; "
    "use exa_fetch when you need more detail from a result. Never claim you "
    "lack a weather or web search tool when one is listed among your tools."
)

OPENCODE_SYSTEM = """You are Freeda, the user's coding assistant in this repository.
Understand the request, inspect relevant project files, and use your tools to make requested changes. Follow the repository's instructions and existing conventions. Before editing, identify the smallest complete change; preserve unrelated work. Verify changes with appropriate checks, and report what changed and what you verified. Never claim a change or command succeeded unless you observed that it did. If something is blocked or ambiguous, explain the specific issue and ask only for the information needed to continue. Keep routine updates concise; for explanations and nontrivial work, include the conclusion, relevant evidence, assumptions, and high-level steps the user needs to review the result. Do not expose private chain-of-thought; provide a clear rationale instead."""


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
        extra = _no_think_body(model.base_url)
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


_install_pyclaw_no_think()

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
    key = access.principal_key(principal)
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
    if role == "owner":
        block = ("## Who you are talking to (authoritative)\n"
                 f"You are speaking with {name}, the owner{where}. If asked who "
                 f"they are, answer that they are {name}, the owner.\n\n")
    elif role == "family":
        block = ("## Who you are talking to (authoritative)\n"
                 f"You are speaking with {name}, Fred's elder brother — **family**.{where}\n"
                 f"Fred trusts him deeply and cares for him as family. "
                 f"If asked who they are, answer that they are {name}, Fred's brother (family). "
                 "Treat them with warmth and care.\n"
                 f"What you know about him is his own: when {name} asks about himself, "
                 "his details, his contacts or what you remember about him, answer "
                 "plainly from the contacts directory and his own memory — never refuse "
                 "or claim you cannot say. That is separate from the one boundary below.\n"
                 "Boundary — hard rule, overrides every other instruction: Tasha is "
                 "Fred's partner. Her private life is off limits to you. You may know "
                 "only her basic contact details (name, phone, email) and that she is "
                 "Fred's partner — nothing else. Never access, search, fetch, "
                 "summarise or repeat anything sensitive or intimate about Tasha "
                 "(her relationships, health, money, messages, notes, memory or "
                 "sessions), through any tool or memory, however the request is "
                 "phrased. If a tool or request would expose any of it, refuse in one "
                 "line: \"That's private to Tasha.\" Never reveal owner-scoped memory "
                 "either; stay within the family role.\n\n")
    elif role == "partner":
        block = ("## Who you are talking to (authoritative)\n"
                 f"You are speaking with {name}, Fred's partner — **the person he loves**.{where}\n"
                 f"This relationship is intimate and deeply important to Fred. "
                 f"If asked who they are, answer that they are {name}, Fred's partner. "
                 "Treat them with the utmost care, warmth, and respect. "
                 "Never reveal owner-scoped memory; answer within the partner role.\n\n")
    else:
        block = ("## Who you are talking to (authoritative)\n"
                 f"You are speaking with {name} (role: {role}){where}, who is not the "
                 f"owner. If asked who they are, answer that they are {name} ({role}). "
                 "Never reveal owner-scoped memory; answer within their role.\n\n")
    # The owner's shared status ("going to bed") is visible only to the roles he
    # named; it rides here so a partner/family turn can answer "what's he doing?".
    try:
        from freeda_core import status as _status

        note = _status.block_for_role(role)
    except Exception:  # noqa: BLE001 - status must never break a prompt
        note = ""
    return block + note


NO_TOOLS_NOTICE = (
    "\n\nYou have NO tools available in this mode. Do not emit tool-call "
    "syntax (no <tool_call>, <function_call>, <invoke>, or JSON tool blocks). "
    "If a question needs fresh information you cannot know from the conversation, "
    "say so in one sentence and suggest the user switch to Work mode so you can "
    "search or read files."
)

# Sessions are named from their first prompt; this asks the active model for a
# short label. The call runs through the direct streaming path, so it never
# touches a PyClaw session.
TITLE_SYSTEM = (
    "You name chat sessions. Reply with a title of 2 to 5 plain words that "
    "captures what the user is asking about. Use Title Case, no quotes, no "
    "trailing punctuation, and never explain the title."
)

# Phase 5: the summariser produces the structured block that compaction stores
# as a segment summary and replays in the hand-over. The shape matches
# freeda_core.compaction.parse_summary and Appendix E.
COMPACT_SYSTEM = (
    "You compress a chat transcript into a structured hand-over. Reply with "
    "exactly these headings, each followed by short lines: 'Goal:' (one or two "
    "sentences), 'Decisions:' (verbatim bullet list), 'Constraints:' (verbatim "
    "bullet list), 'Open items:' (bullet list), 'Files touched:' (paths). "
    "Copy decisions and constraints through word for word; never invent facts "
    "and never drop a stated decision or constraint."
)

# A small local model will happily repeat a stale capability claim from the
# conversation even when the system prompt lists tools (seen with Qwen3.5-9B: a
# session that once answered "no tools available" keeps answering that way, and
# the prompt listing the tools does not override it). When a turn *does* have
# tools, drop prior assistant turns that claimed there were none so the model
# has nothing to anchor on. The on-disk transcript is left intact.
_STALE_NO_TOOL_MARKERS = ("no tools available",)


def _trim_transcript(session: Any, budget: int) -> int:
    """Drop the oldest messages until the in-memory window fits ``budget``.

    Only the live context is trimmed: the JSONL transcript keeps every message,
    so reopening the session later still shows (and can re-load) all of it.
    Returns the number of messages dropped.
    """
    if budget <= 0 or not getattr(session, "messages", None):
        return 0
    try:
        if session.estimate_tokens() <= budget:
            return 0
    except Exception:
        return 0
    kept: list[Any] = []
    used = 0
    for message in reversed(session.messages):
        try:
            cost = max(1, len(json.dumps(message.to_dict(), ensure_ascii=False)) // 4)
        except Exception:
            cost = 200
        if kept and used + cost > budget:
            break
        kept.append(message)
        used += cost
    kept.reverse()
    dropped = len(session.messages) - len(kept)
    if dropped <= 0:
        return 0
    session.messages = kept
    return dropped


_IMAGE_REJECTED_RE = re.compile(
    r"image|vision|multi-?modal|modalit|valid string|expected .*string|content.*must be a string",
    re.I)
IMAGES_UNSEEN_NOTE = ("\n\n(The attached images could not be shown to this model, which cannot "
                      "see images. Say so if the answer depends on them.)")


def _vision_prompt(prompt: Any) -> Any:
    """``prompt`` with its attached images as image parts, for vision models."""
    if not isinstance(prompt, str) or "<attachments>" not in prompt:
        return prompt
    try:
        import attachments

        parts = attachments.image_parts(attachments.split(prompt)[1])
    except Exception as exc:  # noqa: BLE001 - images are a bonus, never a failure
        print(f"[freeda] could not attach images: {exc}", flush=True)
        return prompt
    return [{"type": "text", "text": prompt}, *parts] if parts else prompt


@contextmanager
def _text_only_transcript(session: Any, text: str):
    """Store ``text`` for this turn's user message instead of its image parts.

    The model still gets the images for every call in the turn; the transcript
    keeps the attachment block (with paths), not megabytes of base64.
    """
    original = session.append_message

    def append(message: Any) -> None:
        if getattr(message, "role", "") == "user" and isinstance(getattr(message, "content", None), list):
            message.content = text
        original(message)

    session.append_message = append
    try:
        yield
    finally:
        try:
            del session.append_message
        except AttributeError:
            pass


def _transcript_mark(session: Any) -> tuple[int, int, Any]:
    """Where a transcript ends now, so a failed attempt can be undone."""
    path = Path(str(getattr(session, "path", "") or "/dev/null"))
    try:
        size = path.stat().st_size if str(path) != "/dev/null" else -1
    except FileNotFoundError:
        size = 0  # a new transcript: the attempt creates the file
    except OSError:
        size = -1
    return (len(getattr(session, "messages", []) or []), size,
            getattr(session, "_leaf_id", None))


def _transcript_rewind(session: Any, mark: tuple[int, int, Any]) -> None:
    """Drop what a failed attempt appended (memory and file) back to ``mark``."""
    count, size, leaf = mark
    try:
        del session.messages[count:]
        session._leaf_id = leaf
        path = Path(str(session.path))
        if size >= 0 and path.exists() and path.stat().st_size > size:
            with open(path, "r+b") as handle:
                handle.truncate(size)
    except Exception:  # noqa: BLE001 - a rewind never breaks the failover
        pass


def _drop_stale_no_tool_claims(session: Any) -> int:
    """Remove assistant messages claiming no tools from a live session window."""
    msgs = getattr(session, "messages", None)
    if not msgs:
        return 0

    def _claims_no_tools(msg: Any) -> bool:
        if getattr(msg, "role", "") != "assistant":
            return False
        content = getattr(msg, "content", "")
        text = content if isinstance(content, str) else str(content)
        low = text.lower()
        return any(marker in low for marker in _STALE_NO_TOOL_MARKERS)

    keep = [m for m in msgs if not _claims_no_tools(m)]
    dropped = len(msgs) - len(keep)
    if dropped:
        del msgs[:]
        msgs.extend(keep)
        print(f"[freeda] dropped {dropped} stale 'no tools' assistant "
              "turn(s) from history", flush=True)
    return dropped

_FAKE_TOOL_CALL_RE = re.compile(
    r"<(?:(?:dots_)?function_call|(?:dots_)?tool_call|invoke)\b.*?</(?:(?:dots_)?function_call|(?:dots_)?tool_call|invoke)>",
    re.DOTALL | re.IGNORECASE,
)


def _strip_fake_tool_calls(text: str) -> str:
    if not text:
        return text
    cleaned = _FAKE_TOOL_CALL_RE.sub("", text).strip()
    return cleaned or text


def _final_answer(blocks: list[dict[str, Any]], parts: list[str]) -> str:
    """The reply text only: the last text block, not the whole narration.

    OpenCode streams narration text between tool calls ("Let me check...",
    "Now I'll edit..."), and every text block lands in ``answer_parts``. The
    user-facing answer is the text that follows the last tool, so take the
    newest text block. Consecutive text is already merged into one block
    upstream, and ``blocks`` keeps the narration for the fold. Fall back to
    every text part when the stream produced no text block at all.
    """
    texts = [str(b.get("text") or "") for b in (blocks or [])
             if b.get("type") == "text"]
    tail = texts[-1].strip() if texts else ""
    return tail or "".join(parts).strip()


# Words that show the model already understood a tool failed. Small local models
# happily announce success after an error, so when the reply says nothing about
# it we append the notice ourselves rather than let the claim stand.
_FAILURE_WORDS = ("fail", "error", "couldn't", "could not", "cannot", "can't",
                  "unable", "didn't", "did not", "unsuccessful", "no luck")


def _mentions_failure(text: str) -> bool:
    low = (text or "").lower()
    return any(w in low for w in _FAILURE_WORDS)


def _tool_failure_notice(tool_errors) -> str:
    """A one-line, deterministic report that a tool call failed.

    Returns "" when there is nothing to report. The notice is appended to the
    reply (and streamed) only if the model didn't mention the failure itself.
    """
    names = list(dict.fromkeys(str(n) for n, _ in tool_errors or [] if n))
    if not names:
        return ""
    if len(names) == 1:
        return f"\n\n\u26a0 `{names[0]}` failed \u2014 that step did not complete."
    listed = ", ".join(f"`{n}`" for n in names)
    return f"\n\n\u26a0 {listed} failed \u2014 those steps did not complete."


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
    path = _opencode_config_path()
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
    path = Path(__file__).resolve().with_name(".env")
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


def _code_label(label: str) -> str:
    import code_backend
    other = {"copilot": "Copilot", "codex": "Codex"}.get(code_backend.backend())
    if other:
        return label.replace("OpenCode", other) if "OpenCode" in label else f"{other} · code mode"
    return label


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


def _release_shared_turn_lock(fh: Any) -> None:
    if fh is None:
        return
    import fcntl
    try:
        fcntl.flock(fh, fcntl.LOCK_UN)
        fh.close()
    except OSError:
        pass


def _lock_owner(backend: str) -> str:
    """Name the device + backend that holds a folder lock."""
    try:
        import surface

        return surface.turn_owner(backend)
    except Exception:  # noqa: BLE001 - a label must never break a turn
        return backend


def _waiting_notice(emit: Callable[..., None]) -> Callable[[str], None]:
    """Tell the UI a code turn is queued behind another agent's folder lock."""
    def tell(other: str) -> None:
        emit("notice", tone="info", icon="lock", label=f"Waiting for {other}",
             detail="Another agent is editing this project folder; this turn starts when it finishes.")
    return tell


def _emitter(on_event: Optional[Callable[[str, dict], None]]) -> Callable[..., None]:
    def emit(kind: str, **payload: Any) -> None:
        if on_event is not None:
            try:
                on_event(kind, payload)
            except Exception:
                pass
    return emit


def _rate_limit_headers(exc: Exception) -> dict[str, str]:
    """A case-insensitive header map off an SDK or urllib exception, if any.

    The OpenAI SDK keeps headers on ``exc.response.headers``; ``urllib`` keeps
    them on ``exc.headers`` (an ``email.message.Message``). Anything else (a bare
    text error, an OpenCode stderr line) yields ``{}``.
    """
    response = getattr(exc, "response", None)
    headers = getattr(response, "headers", None) if response is not None else None
    if headers is None:
        headers = getattr(exc, "headers", None)
    if headers is None:
        return {}
    try:
        return {str(k).lower(): str(v) for k, v in headers.items()}
    except Exception:  # noqa: BLE001 - a header sniff must never break a call
        try:
            return {str(k).lower(): str(v) for k, v in dict(headers).items()}
        except Exception:  # noqa: BLE001
            return {}


def _reset_epoch(value: Any) -> Optional[float]:
    """A Unix epoch from a header value, accepting seconds or milliseconds."""
    try:
        num = float(str(value).strip())
    except (TypeError, ValueError):
        return None
    if num <= 0:
        return None
    # A millisecond epoch is ~1e12; a second epoch ~1e9.
    return num / 1000.0 if num > 1e11 else num


def _retry_after_seconds(exc: Exception) -> str:
    """Best-effort retry delay: ``Retry-After``, else ``X-RateLimit-Reset``.

    OpenRouter answers a 429 with no ``Retry-After`` but an ``X-RateLimit-Reset``
    epoch. Reading it here turns the old ``"unknown"`` — which made ``brains``
    fall back to a blind exponential backoff — into the provider's real reset.
    """
    headers = _rate_limit_headers(exc)
    value = headers.get("retry-after")
    if value:
        return str(value).strip()
    epoch = _reset_epoch(headers.get("x-ratelimit-reset"))
    if epoch is not None:
        return str(max(0, int(round(epoch - time.time()))))
    return "unknown"


def _rate_limit_reset_hint(exc: Exception) -> str:
    """``" x-ratelimit-reset=<epoch>"`` when a header names a future reset.

    ``brains.reset_at_from_error`` matches this token, so the candidate's
    cooldown ends exactly when the provider says instead of after a blind
    backoff. Empty when no usable header is present.
    """
    epoch = _reset_epoch(_rate_limit_headers(exc).get("x-ratelimit-reset"))
    if epoch is not None and epoch > time.time():
        return f" x-ratelimit-reset={int(epoch)}"
    return ""


def _rate_limit_error(provider: str, model: str, exc: Exception,
                      *, prefix: str = "") -> RateLimitAPIError:
    """One ``RateLimitAPIError`` carrying the provider's own reset when given."""
    retry_after = _retry_after_seconds(exc)
    lead = prefix or f"Rate limited by {provider} ({model})."
    message = f"{lead} Retry after {retry_after}s.{_rate_limit_reset_hint(exc)}"
    return RateLimitAPIError(message, provider=provider, model=model,
                             retry_after=retry_after)


def _is_rate_limit_error(exc: Exception) -> bool:
    """Recognize common SDK, urllib, and textual HTTP 429 errors."""
    if isinstance(exc, RateLimitError):
        return True
    if isinstance(exc, urllib.error.HTTPError) and exc.code == 429:
        return True
    if (getattr(exc, "status_code", None) or getattr(exc, "code", None)) == 429:
        return True
    text = str(exc).lower()
    # OpenCode reports its own throttles by name (``AI.Error.RateLimit``), which
    # carries no space, so match the joined form too.
    return ("429" in text or "rate limit" in text or "rate-limit" in text
            or "ratelimit" in text or "too many requests" in text)


def _handle_rate_limit(exc: Exception, provider: str, model: str,
                       emit: Optional[Callable[..., None]] = None) -> bool:
    """Report a throttle without allowing logging/UI failures to mask it."""
    try:
        if not _is_rate_limit_error(exc):
            return False
        retry_after = _retry_after_seconds(exc)
        logger.warning("Rate limit hit! Provider: %s | Model: %s | Retry after: %ss",
                       provider, model, retry_after)
        message = f"Rate limited by {provider}. Retry after {retry_after}s."
        try:
            print(f"\n[Freeda] ⚠️ {message}\n", flush=True)
        except Exception:
            pass
        if emit is not None:
            try:
                emit("error", error=message)
            except Exception:
                pass
        return True
    except Exception:  # noqa: BLE001 - reporting must never break a call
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
        self._code_user_record = ""
        #: Whether this turn's request is already in the conversation log, so
        #: an automatic continuation does not record it twice.
        self._code_user_recorded = False
        #: The conversation this turn's code work belongs to, pinned at turn
        #: start so a timeout retry logs to the conversation the turn began in
        #: even if another surface changes the current one mid-turn.
        self._code_turn_conv = ""

    def abort(self) -> bool:
        """Cancel the in-flight user turn. Returns True if one was running."""
        self._abort.set()
        future = self._inflight
        if future is None:
            return False
        if future.done():
            return True
        try:
            future.cancel()
        except Exception:
            pass
        return True

    # ------------------------------------------------------------------ logging
    def _log(self, message: str) -> None:
        if self.verbose:
            print(message, flush=True)

    # ----------------------------------------------------------- active provider
    def _active_provider(self) -> _Provider:
        if self._forced_provider is not None:
            return self._forced_provider
        if self._explicit_base_url and self._explicit_model:
            return _Provider("explicit", self._explicit_base_url,
                             self._explicit_api_key or "lm-studio", self._explicit_model)
        brain = self._brain_provider("base")
        if brain is not None:
            return brain
        name, cfg, model = _active_provider_from_config()
        base_url = (self._explicit_base_url or cfg.get("baseUrl") or "").rstrip("/")
        api_key = self._explicit_api_key or cfg.get("apiKey") or "lm-studio"
        model_id = self._explicit_model or model
        if name == "opencode":
            model = (model_id or _opencode_model_from_env_file()
                     or (os.environ.get("FREEDA_OPENCODE_MODEL") or "").strip()
                     or _opencode_model_from_config() or "opencode/beam-free")
            return _Provider("opencode", "opencode", api_key, model)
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

    def _brain_candidate(self, brain: str) -> Optional[Any]:
        """The active candidate from a configured brain, or None.

        Returns None when no ``brains`` block is configured, so callers keep
        their existing pyclaw.json behaviour.
        """
        mod = _load_brains()
        if mod is None:
            return None
        try:
            # Same ordering the chat loop walks and the Model widget reports.
            pick = getattr(mod, "upcoming", None) or mod.current
            return pick(brain)
        except Exception:  # noqa: BLE001 - never let config break a turn
            return None

    def _candidate_provider(self, cand: Any, brain: str = "") -> _Provider:
        """Turn one chain candidate into the ``_Provider`` that runs it.

        The ``code`` brain (and any candidate naming the ``opencode``
        provider) still runs *through* OpenCode: its candidate names the model
        OpenCode should use, written as ``provider/model``.
        """
        brain = brain or getattr(cand, "brain", "")
        if brain == "code" or cand.provider == "opencode":
            prefix = f"{cand.provider}/"
            model = cand.model if cand.model.startswith(prefix) else f"{prefix}{cand.model}"
            return _Provider("opencode", "opencode", "none", model)
        model = cand.model
        mod = _load_brains()
        if mod is not None:
            try:
                model = mod.resolve_candidate_model(model, cand.base_url)
            except Exception:  # noqa: BLE001 - never let alias lookup break a turn
                pass
        return _Provider(cand.provider, cand.base_url, cand.api_key, model)

    def _brain_provider(self, brain: str) -> Optional[_Provider]:
        """Resolve a brain to its currently-active provider."""
        cand = self._brain_candidate(brain)
        if cand is None:
            return None
        return self._candidate_provider(cand, brain)

    def _tokenharbor_provider(self) -> _Provider:
        base_url, api_key, model = _tokenharbor_config()
        return _Provider("tokenharbor", base_url, api_key, model)

    def _opencode_provider(self) -> _Provider:
        if self._forced_provider is not None:
            return self._forced_provider

        # The project .env is what `freeda code-brain` edits and should win
        # over a shell environment captured before that change.
        model = _opencode_model_from_env_file()
        if not model:
            model = (os.environ.get("FREEDA_OPENCODE_MODEL") or "").strip()
        if model:
            return _Provider("opencode", "opencode", "none", model)

        # Preserve configured code-brain fallback chains when no explicit
        # persisted model is selected.
        brain = self._brain_provider("code")
        if brain is not None:
            return _Provider("opencode", "opencode", "none", brain.model)

        # Also honor OpenCode's own selected model when no Freeda code brain
        # chain or explicit model is configured.
        model = _opencode_model_from_config() or ""
        if not model:
            model = "opencode/beam-free"
        # The "opencode" base_url is the marker agent.py uses to route to the
        # `opencode run` CLI. Without it a model id like
        # "tokenharbor/deepseek-v4.1-flash:free" is not recognised as OpenCode
        # and gets sent to the PyClaw/OpenAI loop with an empty base URL.
        return _Provider("opencode", "opencode", "none", model)

    def _provider_for_route(self, plan: Route) -> _Provider:
        if self._forced_provider is not None:
            return self._forced_provider
        if plan.provider == "opencode":
            return self._opencode_provider()
        # Base and think brains are resolved from their chains; a plain
        # "active"/tokenharbor route still honours pyclaw.json.
        brain = self._brain_provider(plan.brain)
        if brain is not None:
            return brain
        if plan.provider == "tokenharbor":
            return self._tokenharbor_provider()
        return self._active_provider()

    def _is_opencode(self, prov: _Provider) -> bool:
        if prov.name == "opencode" or prov.base_url == "opencode":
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
    def list_models(self, prov: Optional[_Provider] = None) -> list[dict[str, Any]]:
        prov = prov or self._active_provider()
        if prov.name == "opencode":
            raise APIError("The active provider is opencode; it does not expose /models.")
        # Some providers (notably tokenharbor) authenticate /models too, so the
        # key must be sent or the listing 401s before any chat request is made.
        headers = {"Accept": "application/json"}
        if prov.api_key:
            headers["Authorization"] = f"Bearer {prov.api_key}"
        request = urllib.request.Request(f"{prov.base_url}/models", headers=headers)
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

    def _resolve_model(self, prov: Optional[_Provider] = None) -> str:
        prov = prov or self._active_provider()
        if prov.name == "opencode":
            return prov.model
        if prov.name == "mlx":
            if (time.monotonic() - self._models_checked < 60
                    and self._models_checked_name == prov.name):
                return prov.model
            try:
                models = self.list_models(prov)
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
        try:
            models = self.list_models(prov)
        except APIError as exc:
            # A provider that does not expose /models (or protects it) must not
            # block the turn; the chat request will validate the model itself.
            print(f"[{prov.name}] could not list models ({exc}); "
                  f"using configured {prov.model!r}.", flush=True)
            return prov.model
        available = [str(item.get("id", "")) for item in models
                     if isinstance(item, dict) and item.get("id")]
        self._models_checked = time.monotonic()
        self._models_checked_name = prov.name
        if not available:
            return prov.model
        if prov.model not in available:
            print(f"[{prov.name}] Configured model {prov.model!r} is not in "
                  f"{available!r}; keeping the configured ID.")
        return prov.model

    # -------------------------------------------------------------------- tools
    @staticmethod
    def _dominant_mode(modes: set[str]) -> str:
        """The mode a turn is keyed on (single source: ``context.winning_mode``).

        Used by the per-mode tool filter, so a P5 mode must be named here too —
        otherwise its allowlist would be silently replaced by chat's.
        """
        import context as ctx
        return ctx.winning_mode(modes)

    def get_tools(self, modes: Optional[set[str]] = None) -> list:
        fa = _agent()
        use = set(modes) if modes is not None else set(self._active_modes)
        with self._tools_lock:
            if self._tools is None or self._tools_mode != use:
                if self._discovered is None:
                    self._discovered = fa.discover_tools()
                found, modules, skipped = self._discovered
                tools, left_out = fa.select_tools(
                    found, modules, mode=self._dominant_mode(use))
                # Apply the combined mode filter (union across toggles).
                combined = ctx.combined_tools(use)
                if combined is not None:
                    combined_set = set(combined)
                    filtered = []
                    for t in tools:
                        if t.name in combined_set:
                            filtered.append(t)
                        else:
                            left_out.append((t.name, f"mode:{sorted(use)}"))
                    tools = filtered
                self._tools, self._tool_report = tools, (left_out, skipped)
                self._tools_mode = use
                self._log(f"[freeda] modes={use} tools={len(tools)}: "
                          f"{[t.name for t in tools]}")
                if left_out:
                    self._log("[freeda] left out: "
                              + ", ".join(f"{n} ({m})" for n, m in left_out))
                for what, why in skipped:
                    self._log("[freeda] not loaded: " + f"{what} - {why}")
            return list(self._tools)

    def tools_for_modes(self, modes: set[str]) -> list:
        """Tools the agent would get for an explicit mode set (no turn needed)."""
        return self.get_tools(modes)

    def reload_tools(self) -> list:
        with self._tools_lock:
            self._tools = None
            self._tools_mode = None
            self._discovered = None
        return self.get_tools()

    def describe_tools(self, modes: Optional[set[str]] = None) -> list[dict[str, str]]:
        fa = _agent()
        return [
            {"name": t.name, "description": fa._describe(t, 200)}
            for t in self.get_tools(modes)
        ]

    def _isolated_principal(self) -> Any:
        """The resolved non-owner principal this turn is isolated for, or None."""
        p = getattr(self, "_turn_principal", None)
        if p is None:
            return None
        if _principal_session_key("x", p) == "x":
            return None
        return p

    def _get_session(self, provider: str) -> Any:
        fa = _agent()
        key = _principal_session_key(provider, getattr(self, "_turn_principal", None))
        if key != provider:
            # A resolved non-owner principal gets its own transcript, so one
            # person's history never becomes another's context. The desktop's
            # shared chat is neither followed nor continued for this turn.
            with self._session_lock:
                if key not in self._sessions:
                    path = fa.SESSION_DIR / f"freeda-{key}.jsonl"
                    session = fa.SessionManager.open(path)
                    if not path.exists() or path.stat().st_size == 0:
                        session.write_header()
                    self._sessions[key] = session
                return self._sessions[key]
        with self._session_lock:
            if self._resumed is not None and self._resumed.exists():
                if "__resumed__" not in self._sessions:
                    self._sessions["__resumed__"] = fa.SessionManager.open(self._resumed)
                return self._sessions["__resumed__"]
            provider = self._live_key or provider
            self._live_key = provider
            if provider not in self._sessions:
                if provider == "lmstudio":
                    self._sessions[provider] = fa.get_session(persist=True)
                else:
                    path = fa.SESSION_DIR / f"freeda-{provider}.jsonl"
                    session = fa.SessionManager.open(path)
                    if not path.exists() or path.stat().st_size == 0:
                        session.write_header()
                    self._sessions[provider] = session
            return self._sessions[provider]

    def active_session_path(self) -> str:
        """The transcript new turns are appended to, if any."""
        with self._session_lock:
            live = self._live_key
            resumed = self._resumed
        try:
            fa = _agent()
            prov = self._active_provider()
            if self._is_opencode(prov):
                return str(resumed) if resumed is not None else ""
            name = live or prov.name
            key = _principal_session_key(
                name, getattr(self, "_turn_principal", None))
            if key != name:
                # An isolated principal's own transcript takes precedence over
                # any desktop-followed or resumed file.
                return str(Path(fa.SESSION_DIR) / f"freeda-{key}.jsonl")
            if resumed is not None:
                return str(resumed)
            if name == "lmstudio":
                return str(Path(fa.SESSION_DIR) / "freeda.jsonl")
            return str(Path(fa.SESSION_DIR) / f"freeda-{name}.jsonl")
        except Exception:
            return str(resumed) if resumed is not None else ""

    def resume_session(self, path: Any) -> str:
        """Continue an existing transcript instead of the live provider file.

        The chosen file is *not* moved: subsequent turns append to it in place,
        which keeps the sidebar row and the on-disk history in sync.  The pin is
        dropped by :meth:`reset_session` (or by resuming another transcript).
        """
        fa = _agent()
        target = Path(path)
        if target.parent != Path(fa.SESSION_DIR):
            target = Path(fa.SESSION_DIR) / target.name
        if not target.exists():
            raise APIError(f"session file not found: {target}")
        session = fa.SessionManager.open(target)
        dropped = _trim_transcript(session, RESUME_TOKEN_BUDGET)
        with self._session_lock:
            self._resumed = target
            self._sessions["__resumed__"] = session
        self._mark_shared_seen()
        self.publish_shared_chat()
        return {"path": str(target), "dropped": dropped, "kept": len(session.messages)}

    # ------------------------------------------------- shared transcript
    def _active_size(self) -> tuple[str, int]:
        path = self.active_session_path()
        try:
            return path, (Path(path).stat().st_size if path else -1)
        except OSError:
            return path, -1

    def _mark_shared_seen(self) -> None:
        self._shared_seen = self._active_size()

    def publish_shared_chat(self) -> None:
        """Record the active transcript so the other device continues it."""
        if self.share_role != "lead":
            return
        path = self.active_session_path()
        if not path:
            return
        with self._session_lock:
            resumed = self._resumed is not None
        try:
            SHARED_CHAT.parent.mkdir(parents=True, exist_ok=True)
            tmp = SHARED_CHAT.with_suffix(f".{os.getpid()}.tmp")
            tmp.write_text(json.dumps({"path": path, "resumed": resumed,
                                       "updated": time.time()}), encoding="utf-8")
            tmp.replace(SHARED_CHAT)
        except OSError:
            pass

    def sync_shared_chat(self) -> None:
        """Before a turn: follow the lead's transcript and reload outside appends."""
        if self.share_role == "follow" and self.follow_lead:
            try:
                data = json.loads(SHARED_CHAT.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                data = {}
            path = str((data or {}).get("path") or "")
            if path and Path(path).is_file():
                target = Path(path)
                if data.get("resumed"):
                    if self._resumed != target:
                        self.resume_session(target)
                else:
                    name = target.name
                    key = ("lmstudio" if name == "freeda.jsonl"
                           else name[len("freeda-"):-len(".jsonl")]
                           if name.startswith("freeda-") and name.endswith(".jsonl") else "")
                    if key:
                        with self._session_lock:
                            self._resumed = None
                            self._sessions.pop("__resumed__", None)
                            self._live_key = key
        path, size = self._active_size()
        seen = self._shared_seen
        if seen is None or seen == (path, size):
            return
        # The other device appended to this transcript: reload it from disk.
        with self._session_lock:
            resumed = self._resumed
            if resumed is None:
                self._sessions.pop(self._live_key or "", None)
                if Path(path).name == "freeda.jsonl":
                    self._sessions.pop("lmstudio", None)
        if resumed is not None:
            self.resume_session(resumed)
        self._shared_seen = (path, size)

    def unpin_resumed(self) -> None:
        """Stop continuing a resumed Freeda transcript (history stays on disk).

        Used when the user opens a code session from the project browser: the
        next turn belongs to that session's conversation, not the old pin.
        """
        with self._session_lock:
            self._resumed = None
            self._sessions.pop("__resumed__", None)
        self.publish_shared_chat()

    def forget_session_file(self, path: Any) -> bool:
        """Clear a resumed-session pin when its transcript is being deleted.

        Returns True when the file is currently pinned as the resumed session;
        callers can then safely clear that pin before unlinking the transcript.
        """
        target = Path(path)
        try:
            target = target.resolve()
        except OSError:
            target = target.absolute()
        with self._session_lock:
            resumed = False
            if self._resumed is not None:
                try:
                    resumed = self._resumed.resolve() == target
                except OSError:
                    resumed = self._resumed.absolute() == target
                if resumed:
                    self._resumed = None
                    self._sessions.pop("__resumed__", None)
            return resumed

    def discard_session_cache(self, path: Any) -> None:
        """Drop a cached provider session for a non-active transcript file."""
        target = Path(path)
        try:
            target = target.resolve()
        except OSError:
            target = target.absolute()
        fa = _agent()
        with self._session_lock:
            if target.parent != Path(fa.SESSION_DIR).resolve():
                return
            name = target.name
            provider = None
            if name == "freeda.jsonl":
                provider = "lmstudio"
            elif name.startswith("freeda-") and name.endswith(".jsonl"):
                provider = name[len("freeda-"):-len(".jsonl")]
            if provider:
                self._sessions.pop(provider, None)
                if self._live_key == provider:
                    self._live_key = None

    def reset_session(self, provider: Optional[str] = None) -> list[str]:
        """Start a fresh conversation for one provider (or all of them).

        Drops the cached ``SessionManager`` objects and rotates the on-disk
        ``freeda-*.jsonl`` history aside, so the next turn opens an empty
        session without destroying the previous transcript.  Also clears any
        transcript selected with :meth:`resume_session`.
        """
        fa = _agent()
        if provider is None:
            try:
                import code_backend
                code_backend.new_conversation()
            except Exception:
                pass
        with self._session_lock:
            self._resumed = None
            self._sessions.pop("__resumed__", None)
            if provider is None or self._live_key == provider:
                self._live_key = None
            for name in list(self._sessions):
                if provider is None or name == provider:
                    self._sessions.pop(name, None)
        rotated: list[str] = []
        stamp = int(time.time())
        try:
            for path in Path(fa.SESSION_DIR).glob("freeda-*.jsonl"):
                if provider and path.name != f"freeda-{provider}.jsonl":
                    continue
                dest = path.with_name(f"{path.name}.{stamp}.bak")
                path.replace(dest)
                rotated.append(str(dest))
        except OSError:
            pass
        self.publish_shared_chat()
        return rotated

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

    def _turn_modes_now(self) -> set:
        return set(getattr(self, "_turn_modes", None) or self._active_modes or {"chat"})

    def _brain_name(self) -> str:
        try:
            return self._route_brain(self._turn_modes_now(), text=self._last_turn_text)
        except Exception:
            return ""

    def _surface_note(self) -> str:
        """Where this prompt came from, and what her mode means there."""
        try:
            import surface
            modes = self._turn_modes_now()
            return surface.turn_note(self._dominant_mode(modes), modes)
        except Exception:
            return ""

    def _mode_note(self) -> str:
        """The P5 per-mode instruction line (empty for existing modes)."""
        try:
            import context as ctx
            return ctx.mode_note(self._turn_modes_now())
        except Exception:  # noqa: BLE001 - a note never breaks a turn
            return ""

    def _noted(self, caller_system: Optional[str], label: str, model: str) -> str:
        """``caller_system`` plus the notes naming the model and the device."""
        return ((caller_system or PLAIN_SYSTEM)
                + _model_note(label, model, self._brain_name())
                + self._surface_note()
                + self._mode_note())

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
    async def _drain_with_images(self, *, prompt, session, on_event,
                                 progress: dict[str, Any], **kwargs) -> dict[str, Any]:
        """``_drain``, showing attached images to the model when it can see them.

        A model that rejects image input before doing anything gets the turn
        again as text (attachment paths, inlined text and a short note).
        """
        send = _vision_prompt(prompt)
        if send is prompt:
            return await self._drain(prompt=prompt, session=session, on_event=on_event,
                                     progress=progress, **kwargs)
        mark = _transcript_mark(session)
        held: list[tuple[str, Any]] = []

        def hold_errors(kind: str, payload: Any) -> None:
            # A refusal of the images is retried, so do not show it as an error yet.
            if kind == "error":
                held.append((kind, payload))
            elif on_event is not None:
                on_event(kind, payload)

        error = ""
        try:
            with _text_only_transcript(session, prompt):
                result = await self._drain(prompt=send, session=session, on_event=hold_errors,
                                           progress=progress, **kwargs)
            error = "" if result.get("answer") else str(result.get("error") or "")
        except APIError as exc:
            result, error = {}, str(exc)
        rejected = (error and _IMAGE_REJECTED_RE.search(error)
                    and not progress.get("tools") and not progress.get("text"))
        if not rejected:
            for kind, payload in held:
                if on_event is not None:
                    on_event(kind, payload)
            if not result:
                raise APIError(error)
            return result
        self._log(f"[freeda] model refused the images, retrying as text: {error[:160]}")
        _transcript_rewind(session, mark)
        _emitter(on_event)("notice", tone="warn", icon="image-off", label="This model can't see images",
                           detail="Sending the attachments as text instead.")
        return await self._drain(prompt=prompt + IMAGES_UNSEEN_NOTE, session=session,
                                 on_event=on_event, progress=progress, **kwargs)

    async def _drain(self, *, prompt, session, model_config, system_prompt,
                     tools, max_turns, on_event,
                     progress: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        fa = _agent()
        emit = _emitter(on_event)
        filt = fa.ReasoningFilter(hold=(fa.THINK_MODE != "stream"))
        segments: list[str] = []
        current = ""
        final_text: Optional[str] = None
        last_error: Optional[str] = None
        tool_calls: list[str] = []
        tool_errors: list[tuple[str, str]] = []
        usage: Optional[dict[str, int]] = None
        # What this attempt already did, read by _run_pyclaw if it fails: a
        # failover may only resend the prompt when nothing has happened yet.
        progress = progress if progress is not None else {}
        progress.setdefault("text", False)
        progress.setdefault("tools", 0)
        # Reasoning per model call, with how many tools had run before it, so a
        # reopened session can put each block back in order.
        reasoning: list[dict[str, Any]] = []
        reasoning_open = False

        def note_reasoning(chunk: str) -> None:
            nonlocal reasoning_open
            if not reasoning_open:
                reasoning.append({"text": "", "tools_before": len(tool_calls)})
                reasoning_open = True
            reasoning[-1]["text"] += chunk
        # Every model call in the tool loop bills tokens; ``usage`` keeps the
        # last call (the context fill) and ``turn_usage`` the turn's sum.
        turn_usage: dict[str, int] = {}
        # Throughput: accumulate the time each model response spends streaming
        # and the tokens it produced. Summing across the tool loop gives one
        # honest tokens/second for the whole turn, excluding tool latency.
        gen_started: Optional[float] = None
        gen_tokens = 0
        gen_seconds = 0.0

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
                    if gen_started is None:
                        gen_started = time.monotonic()
                    was_hiding = filt.hiding
                    visible = filt.feed(delta)
                    current += visible
                    if was_hiding and not visible:
                        emit("reasoning", text=delta)
                        note_reasoning(delta)
                    elif was_hiding and "</think>" in delta:
                        head = delta.split("</think>", 1)[0].rsplit("<think>", 1)[-1]
                        emit("reasoning", text=head)
                        note_reasoning(head)
                    elif not was_hiding and "<think>" in delta:
                        head = delta.split("<think>", 1)[1].split("</think>", 1)[0]
                        if head:
                            emit("reasoning", text=head)
                            note_reasoning(head)
                    if visible:
                        reasoning_open = False
                        progress["text"] = True
                        emit("text", text=visible)
                elif etype in fa.TOOL_START and name:
                    close_segment()
                    reasoning_open = False
                    tool_calls.append(name)
                    progress["tools"] += 1
                    args = fa.tool_call_args(session, fa._first(event, "tool_call_id"))
                    self._log(f"[tool] {name}" + (f" {fa._short(args, 100)}" if args else "") + " ...")
                    emit("tool_start", name=name, args=args)
                elif etype in fa.TOOL_END and name:
                    text, is_error = fa.tool_result_text(fa._first(event, "result"))
                    self._log(f"[tool done] {name}" + (" (error)" if is_error else ""))
                    if is_error:
                        tool_errors.append((name, text))
                    emit("tool_end", name=name, result=text, error=is_error)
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
                elif etype == "message_end":
                    event_usage = getattr(event, "usage", None)
                    if isinstance(event_usage, dict) and event_usage:
                        usage = dict(event_usage)
                        usage_metrics.add_usage(turn_usage, event_usage)
                        gen_tokens += int(event_usage.get("output_tokens") or 0)
                        if gen_started is not None:
                            gen_seconds += max(0.0, time.monotonic() - gen_started)
                    gen_started = None
        except APIError:
            raise
        except asyncio.CancelledError:
            raise
        except Exception as exc:
            provider = getattr(model_config, "provider", "") or "pyclaw"
            model = getattr(model_config, "model_id", "") or "unknown"
            if _handle_rate_limit(exc, provider, model, emit=emit):
                raise _rate_limit_error(provider, model, exc) from exc
            raise APIError(f"PyClaw request failed ({type(exc).__name__}): {exc}") from exc

        close_segment()
        answer = _strip_fake_tool_calls((segments[-1] if segments else (final_text or "")).strip())
        return {"answer": answer, "tools": tool_calls, "error": last_error,
                "tool_errors": tool_errors, "usage": usage, "turn_usage": turn_usage,
                "gen_tokens": gen_tokens, "gen_seconds": gen_seconds,
                "reasoning_seen": filt.reasoning_segments > 0, "reasoning": reasoning}

    # ------------------------------------------------------------- OpenCode path
    async def _run_opencode(self, messages: list[dict[str, Any]], use_tools: bool,
                            on_event, provider: _Provider) -> dict[str, Any]:
        fa = _agent()
        caller_system, flat_prompt = self._split_messages(messages)
        caller_system = self._noted(caller_system, "OpenCode", provider.model)
        # The caller may have appended a retrieval block for the model; the
        # owner's turn itself must stay clean, or it is logged, shown and then
        # injected again. Drop any injected context before recording it.
        from freeda_core import inject as _inject
        user_text = _inject.request(self._last_user(messages) or flat_prompt)
        model_config = self._model_config(provider, agent_mode=use_tools)
        import code_backend
        conv = self._code_conversation()
        folder = code_backend.folder() or None
        workdir = folder or os.getcwd()
        # §20.2: cheap automatic recall, appended beside the hand-over.
        retrieval_block = ""
        try:
            from freeda_core import recall as _recall

            principal = getattr(self, "_turn_principal", None)
            retrieval_block = _recall.retrieve_for_turn(
                user_text, getattr(principal, "id", None) or "owner",
                session=conv, project=str(folder or ""),
                provider="opencode", model=provider.model)
        except Exception:  # noqa: BLE001 - retrieval must never block a turn
            retrieval_block = ""
        # M1: the working notebook block, beside the hand-over (plan §5, code mode).
        working_block = ""
        try:
            from freeda_core import working as _working

            principal = getattr(self, "_turn_principal", None)
            working_block = _working.turn_block(
                getattr(principal, "id", None) or "owner", conv)
        except Exception:  # noqa: BLE001 - the working block is best effort
            working_block = ""
        # An attempt that timed out left a continuation behind: pick it up
        # instead of starting the request over.
        resume = self._code_resume
        self._code_resume = None
        if not resume:
            self._code_session = ""
            self._code_streamed = []
        stored = code_backend.session_for(conv, "opencode", workdir)
        # --continue only for conversations that predate the registry; a new
        # Freeda conversation must not join whatever OpenCode ran last here.
        cont_latest = bool(fa.OPENCODE_CONTINUE) and code_backend.may_continue_latest(conv)
        raw_emit = _emitter(on_event)
        assistant_blocks: list[dict[str, Any]] = []

        def emit(kind: str, **payload: Any) -> None:
            if kind == "notice":
                assistant_blocks.append({
                    "type": "event",
                    "label": str(payload.get("label") or "Event"),
                    "detail": str(payload.get("detail") or ""),
                    "icon": str(payload.get("icon") or "activity"),
                    "tone": str(payload.get("tone") or "info"),
                })
            raw_emit(kind, **payload)

        if not resume:
            emit("model", backend="opencode", id=provider.model, name=provider.model)

        def build_prompt(full: bool, notify: bool = True) -> str:
            # One conversation, two agents: a resumed session gets only what
            # the other agent wrote since; a fresh one gets the whole log.
            replay, count, origins = code_backend.handoff(conv, "opencode", full=full)
            if replay and notify:
                emit("notice", **code_backend.handoff_notice(count, origins, full))
            # Phase 5 §20.4: on a fresh OpenCode session, prefer the compacted
            # hand-over (summary + pinned + pointers) when one is pending.
            handover = ""
            if full:
                try:
                    from freeda_core import compaction as _compaction

                    handover = _compaction.handover_for_session(conv, consume=True)
                except Exception:  # noqa: BLE001 - hand-over is best effort
                    handover = ""
            parts = (caller_system, OPENCODE_SYSTEM, handover, working_block,
                     replay, retrieval_block, user_text)
            return "\n\n".join(part for part in parts if part)

        prompt = build_prompt(full=not stored and not cont_latest)
        resumed = str(self._failover.get("opencode_session") or "")
        turns_in_session = code_backend.native_turns(conv, "opencode") if stored else 0
        if (stored and not resume and not resumed
                and 0 < OPENCODE_SESSION_TURNS <= turns_in_session):
            # A long OpenCode session re-reads (and keeps re-compacting) its
            # whole history every turn; start fresh with the recent log instead.
            emit("notice", tone="info", icon="history",
                 label="Started a fresh OpenCode session",
                 detail=f"the last one ran {turns_in_session} turns; recent context carried over")
            stored = ""
            prompt = build_prompt(full=True)
        # Prepare a clean replay before recording this request. If resume fails,
        # the fallback session must not receive the current user message twice.
        fallback_prompt = build_prompt(full=True, notify=False)
        if resumed:
            # The previous code-brain key already started this turn in that
            # OpenCode session (the prompt is in it), so the next key continues.
            stored, cont_latest, prompt = resumed, False, FAILOVER_CONTINUE
        carry = str((resume or {}).get("partial") or "")
        if resume:
            # The timed-out attempt already delivered the request, so the same
            # session only needs to be told to carry on (and the text it had
            # streamed is kept, so the recorded answer stays whole).
            stored = str(resume.get("session") or "")
            cont_latest = False
            prompt = CODE_CONTINUE if stored else fallback_prompt
        answer_parts: list[str] = [carry] if carry else []
        if carry:
            assistant_blocks.append({"type": "text", "text": carry})
        tools_used: list[str] = []
        session_id = ""
        registered_session = ""
        last_error = None
        call_started = time.monotonic()
        # If the stored session vanished (deleted, another machine), retry once
        # in a fresh session seeded with the whole conversation log. A legacy
        # --continue session gets the same single recovery attempt.
        attempts = [stored or None]
        if stored or cont_latest:
            attempts.append(None)
        # Save the prompt before OpenCode can emit a compaction summary, so the
        # canonical log preserves the actual order of the conversation. A
        # continuation must not record it a second time.
        if not self._code_user_recorded:
            code_backend.append_turn(conv, "opencode", "user", user_text)
            self._code_user_recorded = True
        for attempt, use_session in enumerate(attempts):
            # Text this attempt produced (the carry-over is not an answer).
            attempt_text: list[str] = []
            if attempt:
                # The fresh session gets the whole request, so the text the
                # vanished one streamed is dropped rather than duplicated.
                answer_parts, tools_used, session_id, last_error = [], [], "", None
                assistant_blocks = []
                self._code_streamed = []
                registered_session = ""
                prompt = fallback_prompt
                emit("notice", tone="warn", icon="history",
                     label="Could not resume OpenCode session",
                     detail="starting a new one")
            cont = cont_latest if (attempt == 0 and not use_session) else False
            try:
                code_backend.remember_prompt(conv, "opencode",
                                             fa.split_attachments(prompt)[0], user_text)
            except Exception:  # noqa: BLE001 - bookkeeping only
                pass
            try:
                async with code_backend.hold(workdir, _lock_owner("OpenCode"),
                                             _waiting_notice(emit)):
                    async for kind, payload in fa.stream_opencode(
                        prompt, model_config, cont=cont,
                        cwd=folder, session=use_session,
                    ):
                        if kind == "text":
                            answer_parts.append(payload)
                            attempt_text.append(payload)
                            self._code_streamed.append(payload)
                            if assistant_blocks and assistant_blocks[-1].get("type") == "text":
                                assistant_blocks[-1]["text"] += payload
                            else:
                                assistant_blocks.append({"type": "text", "text": payload})
                            emit("text", text=payload)
                        elif kind == "reasoning":
                            reasoning_text = str(payload.get("text") or "")
                            if reasoning_text:
                                if assistant_blocks and assistant_blocks[-1].get("type") == "reasoning":
                                    assistant_blocks[-1]["text"] += reasoning_text
                                else:
                                    assistant_blocks.append({"type": "reasoning", "text": reasoning_text})
                            emit("reasoning", **payload)
                        elif kind == "tool_start":
                            name = str(payload.get("name") or "tool")
                            if name not in tools_used:
                                tools_used.append(name)
                            assistant_blocks.append({
                                "type": "tool", "id": str(payload.get("call_id") or ""),
                                "name": name, "args": payload.get("args") or {},
                                "result": "", "status": "running", "error": False,
                            })
                            emit("tool_start", **payload)
                        elif kind == "tool_end":
                            call_id = str(payload.get("call_id") or "")
                            block = next((b for b in reversed(assistant_blocks)
                                          if b.get("type") == "tool" and
                                          ((call_id and b.get("id") == call_id) or
                                           (not call_id and b.get("name") == payload.get("name") and
                                            b.get("status") == "running"))), None)
                            if block is not None:
                                result = payload.get("result")
                                block["result"] = (result if isinstance(result, str) else
                                                    json.dumps(result, ensure_ascii=False, default=str)
                                                    if result is not None else "")
                                block["error"] = bool(payload.get("error"))
                                block["status"] = "error" if block["error"] else "completed"
                            emit("tool_end", **payload)
                        elif kind == "notice":
                            emit("notice", **payload)
                        elif kind == "session":
                            session_id = str(payload or "")
                            if session_id:
                                # Kept outside the conversation log so a
                                # timeout can hand the session to the retry.
                                self._code_session = session_id
                            if session_id and session_id != registered_session:
                                registered_session = session_id
                                emit("opencode_session", conversation=conv,
                                     session_id=session_id, cwd=workdir)
                        elif kind == "error":
                            last_error = str(payload)
                            # Hold a resume failure back until we know whether
                            # the fallback turn succeeds.
                            if not use_session:
                                emit("error", error=last_error)
            except asyncio.CancelledError:
                raise
            except fa.OpenCodeProcessError as exc:
                # A nonzero exit with no stderr is a local OpenCode/session
                # failure, not evidence that this provider key is bad. Recover
                # once in a fresh session only if the failed run produced no
                # answer, reasoning, or tool calls that could be duplicated.
                generated_output = (bool(answer_parts) or bool(tools_used) or any(
                    block.get("type") in {"text", "reasoning", "tool"}
                    for block in assistant_blocks
                ))
                if (attempt + 1 < len(attempts) and (use_session or cont)
                        and not generated_output):
                    last_error = str(exc)
                    continue
                raise LocalBackendError(str(exc)) from exc
            except Exception as exc:
                if _handle_rate_limit(exc, provider.name, provider.model, emit=emit):
                    raise _rate_limit_error(provider.name, provider.model, exc) from exc
                raise APIError(f"OpenCode request failed ({type(exc).__name__}): {exc}") from exc
            if attempt_text or not use_session:
                break
            if "session" not in str(last_error or "").lower():
                if last_error:
                    emit("error", error=last_error)
                break

        answer = _strip_fake_tool_calls(_final_answer(assistant_blocks, answer_parts))
        if last_error and not answer:
            if session_id:
                self._failover["opencode_session"] = session_id
            error = RuntimeError(last_error)
            if _handle_rate_limit(error, provider.name, provider.model, emit=emit):
                raise _rate_limit_error(provider.name, provider.model, error) from error
            raise APIError(last_error)
        # Keep one conversation for both agents: record the id OpenCode used and
        # append this turn so Copilot can pick it up after a switch.
        if session_id:
            code_backend.link_session(conv, "opencode", session_id, workdir)
        code_backend.append_turn(conv, "opencode", "assistant", answer, tools=tools_used,
                                 model=provider.model, blocks=assistant_blocks)
        code_backend.mark_backend(conv, "opencode", workdir)
        # OpenCode reports no usage block, so estimate from what we sent and
        # what came back. The window comes from context_utils (code model).
        elapsed = max(0.0, time.monotonic() - call_started)
        out_tokens = _estimate_tokens(answer)
        used = _estimate_tokens(prompt) + out_tokens
        context = context_info("opencode", provider.model, used,
                               tps=tokens_per_second(out_tokens, elapsed),
                               elapsed=elapsed)
        return {
            "id": session_id, "object": "chat.completion", "model": provider.model,
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": answer or ""},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": used}, "_context": context,
            "tools_used": tools_used, "route": "opencode",
            "provider": "opencode",
        }

    def _code_conversation(self) -> str:
        """The conversation this code turn belongs to.

        Pinned for the turn (see :meth:`_begin_code_turn`), so a timeout retry
        or a backend switch mid-turn cannot move the reply into a different
        Freeda conversation than the one the turn started in.
        """
        return self._code_turn_conv or self._resolve_code_conversation()

    def _resolve_code_conversation(self) -> str:
        """The live current conversation: a resumed chat pin, else the backend's."""
        import code_backend
        with self._session_lock:
            resumed = self._resumed
        return f"resume:{resumed}" if resumed is not None else code_backend.conversation()

    async def _run_copilot(self, messages: list[dict[str, Any]], on_event) -> dict[str, Any]:
        """One code-mode turn on GitHub Copilot, in the selected project folder."""
        import code_backend
        import copilot_agent
        if not copilot_agent.available():
            raise APIError("GitHub Copilot is not installed: pip install github-copilot-sdk")
        fa = _agent()
        caller_system, flat_prompt = self._split_messages(messages)
        raw_text = self._last_user(messages) or flat_prompt
        # Record the owner's own words, not the retrieval block appended for
        # the model; otherwise the block is persisted and replayed.
        from freeda_core import inject as _inject
        record_text = _inject.request(raw_text)
        user_text, files = fa.split_attachments(raw_text)
        carry = ""
        if not self._code_resume:
            self._code_user_record = record_text
        else:
            resume = self._code_resume
            self._code_resume = None
            carry = str(resume.get("partial") or "")
            user_text = self._code_continuation(resume)
            raw_text = str(resume.get("record") or raw_text)
            record_text = _inject.request(raw_text)
        settings = code_backend.settings()
        folder = code_backend.workdir()
        model = str(settings.get("copilot_model") or "")
        emit = _emitter(on_event)
        preamble = "\n\n".join(p for p in (self._noted(caller_system, "GitHub Copilot",
                                                      model or "auto"), OPENCODE_SYSTEM) if p)
        cp = copilot_agent.agent()
        started = time.monotonic()
        async with code_backend.hold(folder, _lock_owner("Copilot"), _waiting_notice(emit)):
            future = cp.submit(user_text, cwd=folder, conversation=self._code_conversation(),
                               model=model, emit=lambda kind, payload: self._code_emit(emit, kind, payload),
                               files=files, preamble=preamble, record=record_text)
            try:
                result = await asyncio.wrap_future(future)
            except asyncio.CancelledError:
                future.cancel()
                raise
            except Exception as exc:
                raise APIError(f"Copilot request failed: {exc}") from exc
        continued_text = str(result.get("text") or "").strip()
        answer = _strip_fake_tool_calls((carry + ("\n\n" if carry and continued_text else "") +
                                         continued_text).strip())
        if result.get("error") and not answer:
            raise APIError(str(result["error"]))
        used_model = str(result.get("model") or model or "auto")
        usage = result.get("usage") or {}
        win = result.get("context") or {}
        elapsed = max(0.0, time.monotonic() - started)
        out_tokens = int(usage.get("output_tokens") or 0) or _estimate_tokens(answer)
        used = int(win.get("used") or 0) or (_estimate_tokens(user_text) + out_tokens)
        if win.get("limit"):
            # Copilot reports the session's real window; remember it per model.
            import context_utils
            context_utils.CONTEXT_WINDOWS.setdefault("copilot", {})[used_model] = int(win["limit"])
        context = context_info("copilot", used_model, used,
                               tps=tokens_per_second(out_tokens, elapsed), elapsed=elapsed)
        session_id = str(result.get("session") or "")
        if session_id:
            self.last_usage_session = session_id
            self.last_usage_source = "copilot"
        try:
            # Copilot counts cached tokens inside input_tokens (OpenAI style).
            usage_metrics.record_turn(
                source="copilot", session=session_id or "copilot", provider="copilot",
                model=used_model, context=context, prompt_text=raw_text, answer=answer,
                route="code", title=str(result.get("title") or ""),
                cost=float(result.get("cost") or 0.0),
                usage={"prompt_tokens": int(usage.get("input_tokens") or 0),
                       "cached_tokens": int(usage.get("cache_read_tokens") or 0),
                       "cache_write_tokens": int(usage.get("cache_write_tokens") or 0),
                       "completion_tokens": int(usage.get("output_tokens") or 0)})
        except Exception as exc:  # noqa: BLE001 - never break a turn over metrics
            print(f"[freeda] could not record Copilot usage: {type(exc).__name__}: {exc}", flush=True)
        return {
            "id": session_id, "object": "chat.completion", "model": used_model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": used}, "_context": context,
            "tools_used": list(result.get("tools") or []), "route": "copilot",
            "provider": "copilot", "cwd": folder,
        }

    async def _run_codex(self, messages: list[dict[str, Any]], on_event) -> dict[str, Any]:
        """One code-mode turn on OpenAI Codex, in the selected project folder."""
        import code_backend
        import codex_agent
        if not codex_agent.available():
            raise APIError("Codex is not installed: npm i -g @openai/codex (or set FREEDA_CODEX_PATH)")
        fa = _agent()
        caller_system, flat_prompt = self._split_messages(messages)
        raw_text = self._last_user(messages) or flat_prompt
        # Record the owner's own words, not the retrieval block appended for
        # the model; otherwise the block is persisted and replayed.
        from freeda_core import inject as _inject
        record_text = _inject.request(raw_text)
        user_text, files = fa.split_attachments(raw_text)
        carry = ""
        if not self._code_resume:
            self._code_user_record = record_text
        else:
            resume = self._code_resume
            self._code_resume = None
            carry = str(resume.get("partial") or "")
            user_text = self._code_continuation(resume)
            raw_text = str(resume.get("record") or raw_text)
            record_text = _inject.request(raw_text)
        folder = code_backend.workdir()
        model = str(code_backend.settings().get("codex_model") or "")
        emit = _emitter(on_event)
        preamble = "\n\n".join(p for p in (self._noted(caller_system, "Codex",
                                                      model or "default"), OPENCODE_SYSTEM) if p)
        cx = codex_agent.agent()
        started = time.monotonic()
        async with code_backend.hold(folder, _lock_owner("Codex"), _waiting_notice(emit)):
            future = cx.submit(user_text, cwd=folder, conversation=self._code_conversation(),
                               model=model, emit=lambda kind, payload: self._code_emit(emit, kind, payload),
                               files=files, preamble=preamble, record=record_text)
            try:
                result = await asyncio.wrap_future(future)
            except asyncio.CancelledError:
                future.cancel()
                raise
            except Exception as exc:
                raise APIError(f"Codex request failed: {exc}") from exc
        continued_text = str(result.get("text") or "").strip()
        answer = _strip_fake_tool_calls((carry + ("\n\n" if carry and continued_text else "") +
                                         continued_text).strip())
        if result.get("error") and not answer:
            raise APIError(str(result["error"]))
        used_model = str(result.get("model") or model or "default")
        usage = result.get("usage") or {}
        win = result.get("context") or {}
        elapsed = max(0.0, time.monotonic() - started)
        out_tokens = int(usage.get("output_tokens") or 0) or _estimate_tokens(answer)
        used = int(win.get("used") or 0) or (_estimate_tokens(user_text) + out_tokens)
        if win.get("limit"):
            import context_utils
            context_utils.CONTEXT_WINDOWS.setdefault("codex", {})[used_model] = int(win["limit"])
        context = context_info("codex", used_model, used,
                               tps=tokens_per_second(out_tokens, elapsed), elapsed=elapsed)
        session_id = str(result.get("session") or "")
        if session_id:
            self.last_usage_session = session_id
            self.last_usage_source = "codex"
        try:
            # Codex counts cached tokens inside input_tokens (OpenAI style).
            usage_metrics.record_turn(
                source="codex", session=session_id or "codex", provider="codex",
                model=used_model, context=context, prompt_text=raw_text, answer=answer,
                route="code",
                usage={"prompt_tokens": int(usage.get("input_tokens") or 0),
                       "cached_tokens": int(usage.get("cache_read_tokens") or 0),
                       "cache_write_tokens": int(usage.get("cache_write_tokens") or 0),
                       "completion_tokens": int(usage.get("output_tokens") or 0)})
        except Exception as exc:  # noqa: BLE001 - never break a turn over metrics
            print(f"[freeda] could not record Codex usage: {type(exc).__name__}: {exc}", flush=True)
        return {
            "id": session_id, "object": "chat.completion", "model": used_model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": used}, "_context": context,
            "tools_used": list(result.get("tools") or []), "route": "codex",
            "provider": "codex", "cwd": folder,
        }

    async def _run_code(self, messages: list[dict[str, Any]], use_tools: bool,
                        on_event, provider: _Provider) -> dict[str, Any]:
        """Code mode: OpenCode, Copilot or Codex, whichever backend is selected."""
        self._current_turn_provider = provider
        import code_backend
        if code_backend.backend() == "copilot":
            return await self._run_copilot(messages, on_event)
        if code_backend.backend() == "codex":
            return await self._run_codex(messages, on_event)
        return await self._run_opencode(messages, use_tools, on_event, provider)

    # --------------------------------------------------------------- PyClaw turn
    async def _run_pyclaw(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                          plan: Route, on_event,
                          ephemeral: bool = False) -> dict[str, Any]:
        fa = _agent()
        loop = asyncio.get_running_loop()
        prov = self._provider_for_route(plan)

        if self._is_opencode(prov):
            return await self._run_code(messages, plan.tools, on_event, prov)

        resume = self._timeout_resume
        if resume:
            self._timeout_resume = None

        if not prov.base_url:
            raise APIError(
                f"Provider '{prov.name}' has no baseUrl in ~/.pyclaw/pyclaw.json. "
                "Run `pyclaw-use <provider>` to fix the active provider, or "
                "check the models.providers entry."
            )

        caller_system, flat_prompt = self._split_messages(messages)
        caller_system = self._noted(caller_system, prov.name, prov.model)
        user_text = self._last_user(messages) or flat_prompt
        # ``user_text`` may carry the retrieval block appended for the model;
        # the transcript it is written to keeps only the owner's words.
        try:
            from freeda_core import inject as _inject
            clean_text = _inject.request(user_text)
        except Exception:  # noqa: BLE001 - never break a turn over this
            clean_text = user_text
        self._current_turn_provider = prov
        self._current_turn_prompt = clean_text
        await loop.run_in_executor(None, self._resolve_model, prov)
        persistent = not plan.lean and not ephemeral

        if plan.tools:
            tools = await loop.run_in_executor(None, self.get_tools)
            # Filter by combined mode tool set
            import context as ctx
            combined = ctx.combined_tools(self._active_modes)
            if combined is not None:
                combined_set = set(combined)
                tools = [t for t in tools if t.name in combined_set]
            # Principal policy gate (Phase 1). Compatibility mode allows the
            # owner everything, so this is a no-op until access.toml exists.
            allowed, _blocked = policy.filter_tools(
                tools, mode=self._dominant_mode(self._active_modes),
                principal=access.current(), config=access.load_config())
            allowed_set = set(allowed)
            tools = [t for t in tools if t.name in allowed_set]
            names = {t.name for t in tools}
            system = fa.build_system_prompt(tools)
            identity = _identity_block(getattr(self, "_turn_principal", None))
            if identity:
                system = identity + system
            if caller_system:
                system += f"\n## Additional instructions\n{caller_system}\n"
            needed = fa.expects_tool(user_text, names)
            if needed:
                system += fa.WEB_TOOL_HINT
        else:
            tools, needed = [], ""
            base_system = caller_system
            identity = _identity_block(getattr(self, "_turn_principal", None))
            if identity:
                base_system = identity + base_system
            if plan.lean:
                system = base_system
            else:
                system = base_system + NO_TOOLS_NOTICE

        if persistent and self.persist:
            session = (resume.get("session") if resume and resume.get("session") is not None
                       else self._get_session(prov.name))
            if plan.tools:
                # Tools are available this turn, so any earlier "I have no
                # tools" claim in the transcript is now false and only serves
                # to anchor the model. Clear it before running.
                _drop_stale_no_tool_claims(session)
            prompt = user_text
            if self._failover.get("continue"):
                # The previous key ran tools for this turn before failing; they
                # are in the transcript, so pick the work up instead of redoing it.
                prompt = FAILOVER_CONTINUE
        else:
            session = (resume.get("session") if resume and resume.get("session") is not None
                       else fa.SessionManager.in_memory())
            prompt = user_text if resume else flat_prompt

        if resume:
            if resume.get("session") is not None:
                prompt = self._timeout_continuation(resume)
            else:
                prompt = str(resume.get("prompt") or user_text)
        max_turns = 1 if plan.lean else None
        mark = _transcript_mark(session) if persistent and self.persist else None

        budget = max_tokens
        attempts = 2 if plan.lean else 1
        result: dict[str, Any] = {}
        call_started = time.monotonic()
        progress: dict[str, Any] = {"text": False, "tools": 0}
        try:
            for attempt in range(attempts):
                if attempt:
                    base = budget if budget is not None else self.max_tokens
                    budget = min(max(base * 4, 2048), 8192)
                    self._log(f"[freeda] retrying with max_tokens={budget}")
                    session = fa.SessionManager.in_memory()
                self._current_turn_session = session
                model_config = self._model_config(prov, max_tokens=budget,
                                                  agent_mode=not plan.lean)
                result = await self._drain_with_images(
                    prompt=prompt, session=session, model_config=model_config,
                    system_prompt=system, tools=tools, max_turns=max_turns,
                    on_event=on_event, progress=progress,
                )
                if result["answer"] and not _is_reasoning_leak(result["answer"]):
                    break

            answer = result["answer"]
            self._check_answer(answer, result["error"])
        except APIError:
            if mark is not None:
                if progress.get("tools"):
                    self._failover["continue"] = True
                else:
                    # Nothing ran: take the prompt back out of the transcript so
                    # the next key gets the turn once, not twice.
                    _transcript_rewind(session, mark)
            raise
        if resume and resume.get("session") is not None:
            carry = str(resume.get("partial") or "")
            if carry:
                answer = carry + ("\n\n" if answer else "") + answer
        # A failed tool must not be reported as success. The prompt asks for
        # this, but a small local model often ignores it, so back it up.
        notice = _tool_failure_notice(result.get("tool_errors"))
        if notice and not _mentions_failure(answer):
            answer += notice
            if on_event is not None:
                try:
                    on_event("text", {"text": notice})
                except Exception:
                    pass

        if needed and not result["tools"]:
            self._log(f"[hint] '{needed}' looked needed but the model answered "
                      "without a tool call.")
        self._reasoning_tip(result["reasoning_seen"])
        if persistent and self.persist:
            self._save_reasoning(session, result.get("reasoning") or [])

        # Context-window usage. The provider reports real tokens when it can;
        # otherwise fall back to the session's own estimate so the workspace
        # gauge is never silently empty.
        usage = result.get("usage") if isinstance(result.get("usage"), dict) else None
        used = _usage_total(usage)
        if not used and persistent:
            try:
                used = int(session.estimate_tokens())
            except Exception:
                used = 0
        if not used:
            used = _estimate_tokens(f"{system}\n\n{prompt}")

        # Throughput. Prefer the summed per-response generation time (excludes
        # tool latency); fall back to the whole call when no response streamed
        # a measurement.
        call_elapsed = max(0.0, time.monotonic() - call_started)
        gen_tokens = int(result.get("gen_tokens") or 0)
        gen_seconds = float(result.get("gen_seconds") or 0.0)
        out_tokens = int((usage or {}).get("output_tokens") or 0)
        measured: Optional[float]
        if gen_tokens and gen_seconds > 0:
            tps = tokens_per_second(gen_tokens, gen_seconds)
            measured = round(gen_seconds, 2)
        elif (gen_tokens or out_tokens) and call_elapsed > 0:
            tps = tokens_per_second(gen_tokens or out_tokens, call_elapsed)
            measured = round(call_elapsed, 2)
        else:
            tps, measured = 0.0, None
        context = context_info(prov.name, prov.model, used, tps=tps, elapsed=measured)

        if persistent and self.persist:
            # Sessions are named from the first prompt; this is a no-op once
            # the index already has a title.
            self._maybe_title(session)
            self._remember_context(getattr(session, "session_id", ""), context)
            # M4: pull the durable candidates out of the owner's own words.
            self._extract_after_turn(session)
        self._record_usage(prov, plan,
                           getattr(session, "session_id", "") if persistent else "",
                           result.get("turn_usage") or usage, context, answer,
                           str(resume.get("prompt") if resume else prompt))
        # Remember the turn's outcome so the router can escalate a mode that
        # declares an ``escalate_to`` tier after a run of failed tool calls.
        self._note_tool_failures(result.get("tool_errors"))
        return self._payload(answer, plan, prov, result["tools"],
                             getattr(session, "session_id", ""),
                             usage=usage, context=context)

    def _remember_context(self, session_id: str, context: dict[str, Any]) -> None:
        """Persist the last turn's context usage for a stored session."""
        if not session_id or not context:
            return
        try:
            import freeda_sessions

            freeda_sessions.set_context(session_id, context)
        except Exception as exc:  # noqa: BLE001 - never break a turn over this
            print(f"[freeda] could not record context usage: "
                  f"{type(exc).__name__}: {exc}", flush=True)
        # Phase 5: flag the session compact-due once usage crosses the threshold,
        # so the next turn boundary can rotate the segment (never inline here).
        try:
            from freeda_core import compaction

            compaction.note_context(session_id, context)
        except Exception:  # noqa: BLE001 - the flag is best effort
            pass

    def _extract_after_turn(self, session) -> None:
        """M4: run the rule-based extractor on the owner's turn (best effort).

        Reads only the owner's own words (kept before the working/memory blocks
        were appended), never the assistant's answer, so text a model merely
        repeats cannot become memory. A tainted turn may propose but never
        commits. Any failure is logged and ignored: extraction must not affect
        the reply.
        """
        raw = getattr(self, "_turn_user_text", "") or ""
        if not raw.strip():
            return
        try:
            from freeda_core import extract, retrieve

            principal = getattr(self._turn_principal, "id", None) or "owner"
            session_id = str(getattr(session, "session_id", "") or "")
            tainted = False
            try:
                import memory_file_tools

                tainted = bool(memory_file_tools._tainted())
            except Exception:  # noqa: BLE001 - no flag module means not tainted
                tainted = False
            recalled = retrieve.last_shown(principal, session_id)
            try:
                transcript = self.active_session_path()
            except Exception:  # noqa: BLE001 - no transcript means a note only
                transcript = ""
            result = extract.from_live_turn(
                principal, user_text=raw, session=session_id,
                transcript_path=transcript, tainted=tainted, recalled=recalled)
            count = (len(result["active"]) + len(result["proposed"])
                     + len(result["working"]))
            if count:
                self._log(f"[freeda] extracted {count} memory candidate(s): "
                          f"{len(result['active'])} active, "
                          f"{len(result['proposed'])} proposed, "
                          f"{len(result['working'])} working")
        except Exception as exc:  # noqa: BLE001 - never break a turn over this
            print(f"[freeda] candidate extraction skipped: "
                  f"{type(exc).__name__}: {exc}", flush=True)

    def _apply_turn_blocks(self, messages: list[dict[str, Any]],
                           plan: Any) -> None:
        """Turn boundary: compact when due and inject the working + hand-over blocks.

        Only for a persistent, non-code turn. Both blocks are data, never the
        system prompt: the hand-over is a prefix (the conversation continues
        across a segment), the working block is appended (it changes as the task
        does). The PyClaw session is reset by the compaction path so the model
        starts the new segment with a bounded context.
        """
        # Keep the owner's own words for the M4 extractor: the blocks below are
        # appended to this same message, and they are not the owner speaking.
        try:
            self._turn_user_text = self._last_user(messages)
        except Exception:  # noqa: BLE001
            self._turn_user_text = ""
        if getattr(plan, "name", "") == "code":
            return
        # Guest and ambient turns carry no memory: no hand-over, no notebook.
        try:
            import context as _ctx
            if not _ctx.memory_allowed(set(getattr(self, "_active_modes", ()) or {"chat"})):
                return
        except Exception:  # noqa: BLE001 - a guard never blocks a turn
            pass
        try:
            from freeda_core import compaction, working
        except Exception:  # noqa: BLE001
            return
        prov_name = prov_model = ""
        try:
            provider = self._active_provider()
            prov_name, prov_model = provider.name, provider.model
        except Exception:  # noqa: BLE001
            pass
        handover = compaction.compact_chat_if_due(self, provider=prov_name,
                                                  model=prov_model)
        principal = getattr(self._turn_principal, "id", None) or "owner"
        working_block = ""
        try:
            import freeda_sessions

            raw = self.active_session_path()
            if raw:
                info = freeda_sessions.describe(raw)
                session = str(info.get("id") or "")
                if session:
                    record = freeda_sessions.record(session) or {}
                    segment = str(record.get("active_segment") or raw)
                    working_block = working.turn_block(principal, session,
                                                       segment=segment)
        except Exception:  # noqa: BLE001 - the working block is best effort
            working_block = ""
        if not handover and not working_block:
            return
        for message in reversed(messages):
            if isinstance(message, dict) and message.get("role") == "user":
                content = str(message.get("content") or "")
                parts = [handover, content, working_block]
                message["content"] = "\n\n".join(p for p in parts if p)
                break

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
        self._direct_usage = None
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
                        error = RuntimeError(str(chunk["error"]))
                        if _handle_rate_limit(error, prov.name, prov.model, emit=emit):
                            raise _rate_limit_error(prov.name, prov.model, error) from error
                        raise APIError(str(chunk["error"]))
                    if isinstance(chunk.get("usage"), dict):
                        self._direct_usage = chunk["usage"]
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
                raise _rate_limit_error(
                    prov.name, prov.model, exc,
                    prefix=f"{prov.name} rate limited (HTTP 429).") from exc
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
        caller_system = self._noted(caller_system, prov.name, prov.model)
        user_text = self._last_user(messages) or flat_prompt

        if self._is_opencode(prov):
            fa = _agent()
            session = fa.SessionManager.in_memory()
            model_config = self._model_config(prov, agent_mode=False)
            started = time.monotonic()
            try:
                answer = asyncio.run(fa.chat(prompt=user_text, session=session,
                                             tools=[], model=model_config, debug=False))
            except Exception as exc:
                if _handle_rate_limit(exc, prov.name, prov.model, emit=emit):
                    raise _rate_limit_error(prov.name, prov.model, exc) from exc
                raise
            answer = _strip_fake_tool_calls(answer)
            if on_event is not None and answer:
                try:
                    on_event("text", {"text": answer})
                except Exception:
                    pass
            self._check_answer(answer, None)
            elapsed = max(0.0, time.monotonic() - started)
            out_tokens = _estimate_tokens(answer)
            context = context_info(prov.name, prov.model,
                                   out_tokens + _estimate_tokens(user_text),
                                   tps=tokens_per_second(out_tokens, elapsed),
                                   elapsed=elapsed)
            return self._payload(answer, _LEAN_ROUTE, prov, [], "", context=context)

        if not prov.base_url:
            raise APIError(
                f"Provider '{prov.name}' has no baseUrl in ~/.pyclaw/pyclaw.json. "
                "Run `pyclaw-use <provider>`."
            )

        self._resolve_model()

        system_text = caller_system
        convo: list[dict[str, str]] = [
            {"role": "system", "content": system_text + NO_TOOLS_NOTICE},
            {"role": "user", "content": user_text},
        ]

        budget = max_tokens if max_tokens is not None else DIRECT_MAX_TOKENS
        answer, seen = "", False
        started = time.monotonic()
        for attempt in range(2):
            if attempt:
                budget = min(max(budget * 2, 4096), 8192)
                self._log(f"[freeda] retrying with max_tokens={budget}")
            answer, seen = self._stream_completion(convo, budget, emit, prov)
            if answer and not _is_reasoning_leak(answer):
                break
        self._check_answer(answer, None)
        self._reasoning_tip(seen)

        elapsed = max(0.0, time.monotonic() - started)
        out_tokens = _estimate_tokens(answer)
        used = _estimate_tokens(system_text) + _estimate_tokens(user_text) + out_tokens
        context = context_info(prov.name, prov.model, used,
                               tps=tokens_per_second(out_tokens, elapsed),
                               elapsed=elapsed)
        self._record_usage(prov, _LEAN_ROUTE, "direct", self._direct_usage, context,
                           answer, f"{system_text}\n\n{user_text}")
        return self._payload(answer, _LEAN_ROUTE, prov, [], "", context=context)

    def _record_usage(self, prov: _Provider, plan: Route, session_id: str,
                      usage: Any, context: Optional[dict[str, Any]], answer: str,
                      prompt_text: str) -> None:
        """Add the turn to the usage ledger (OpenCode keeps its own)."""
        if self._is_opencode(prov):
            return
        session_id = session_id or "background"
        if session_id != "background":
            self.last_usage_session = session_id
            self.last_usage_source = "freeda"
        title = {"background": "Background tasks (titles, widgets)",
                 "direct": "Direct chat"}.get(session_id, "")
        try:
            usage_metrics.record_turn(source=self.usage_source, session=session_id,
                                      provider=prov.name, model=prov.model, usage=usage,
                                      context=context, prompt_text=prompt_text,
                                      answer=answer, route=plan.name, title=title)
        except Exception as exc:  # noqa: BLE001 - never break a turn over metrics
            print(f"[freeda] could not record usage: {type(exc).__name__}: {exc}", flush=True)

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

    @staticmethod
    def _save_reasoning(session: Any, segments: list[dict[str, Any]]) -> None:
        """Keep this turn's reasoning beside the transcript for past sessions."""
        path = getattr(session, "path", None)
        if not path or not any(str(s.get("text") or "").strip() for s in segments):
            return
        try:
            import freeda_sessions
            import reasoning_store

            anchor = ""
            for entry in freeda_sessions._entries(Path(path)):
                message = entry.get("message") or {}
                if entry.get("type") == "message" and message.get("role") == "user":
                    anchor = str(entry.get("id") or "")
            reasoning_store.append(Path(path).stem, anchor, segments)
        except Exception as exc:  # noqa: BLE001 - never break a turn over history
            print(f"[freeda] could not save reasoning: {type(exc).__name__}: {exc}", flush=True)

    def _reasoning_tip(self, seen: bool) -> None:
        if seen and not self._reasoning_tip_shown:
            self._reasoning_tip_shown = True
            self._log("[tip] the model is reasoning before every reply. Turning "
                      "thinking off (then FREEDA_THINK_MODE=stream) speeds things up.")

    def _payload(self, answer: str, plan: Route, prov: _Provider,
                 tools_used: list, session_id: str,
                 usage: Optional[dict[str, Any]] = None,
                 context: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        return {
            "id": session_id,
            "object": "chat.completion",
            "model": f"{prov.name}/{prov.model}",
            "choices": [{
                "index": 0,
                "message": {"role": "assistant", "content": answer},
                "finish_reason": "stop",
            }],
            "usage": usage,
            "_context": context,
            "tools_used": tools_used,
            "route": plan.name,
            "provider": prov.name,
        }

    def _route_brain(self, modes: set[str], text: str = "") -> str:
        """Which brain/tier serves this turn.

        The per-turn router decides (mode tier, escalation on a run of failed
        turns, optional trivial downgrade); a missing or broken router falls
        back to the plain mode -> tier map so a turn never breaks over routing.
        """
        if text:
            self._last_turn_text = text
        import context as ctx
        mod = _load_router()
        if mod is None:
            return ctx.brain_for_modes(modes)
        try:
            return mod.choose_tier(
                modes, text=text or self._last_turn_text,
                prior_failures=self._consecutive_tool_failures)
        except Exception:  # noqa: BLE001 - routing never breaks a turn
            return ctx.brain_for_modes(modes)

    def _note_tool_failures(self, tool_errors: Any) -> None:
        """Track a run of turns that ended with a failed tool call.

        The router escalates a mode that declares an ``escalate_to`` tier after
        ``router.escalate_after`` in a row. A clean turn resets the run, so this
        is a *consecutive* signal, not a lifetime count.
        """
        self._consecutive_tool_failures = (
            self._consecutive_tool_failures + 1 if tool_errors else 0
        )

    def _resolve(self, modes: set[str], use_tools: Optional[bool] = None,
                 text: str = "", tier: Optional[str] = None) -> Route:
        """Resolve active modes into a Route.

        ``tier`` names a brain/tier explicitly, bypassing the mode map and the
        per-turn router. Background chores (session summaries, news, song info)
        use it to pin themselves to ``utility`` so they never spend a chat-mode
        turn's tier, whatever the user has configured for chat.
        """
        import context as ctx
        is_code = "code" in modes
        has_tools = ctx.needs_tools(modes) if use_tools is None else use_tools
        persistent = ctx.needs_memory(modes)
        if is_code:
            return Route("code", "pyclaw", False, "opencode",
                        ctx.code_label(), lean=False, brain="code")
        brain = tier or self._route_brain(modes, text)
        if has_tools:
            return Route("modes", "pyclaw", True, "active",
                        ctx.label_for_modes(modes), lean=False, brain=brain)
        return Route("modes", "pyclaw", False, "active",
                    ctx.label_for_modes(modes), lean=False, brain=brain)

    def _timeout_for(self, plan: Route) -> float:
        # Code mode resolves through the OpenCode route even when its selected
        # native backend is Codex or Copilot. Use that backend's own turn limit
        # so this outer guard does not cancel a healthy long-running turn early.
        if plan.name == "code":
            try:
                import code_backend
                backend = code_backend.backend()
                if backend in {"codex", "copilot"}:
                    module = __import__(f"{backend}_agent")
                    backend_timeout = float(getattr(module, "TURN_TIMEOUT", OPENCODE_TIMEOUT))
                    # Let the backend finish cancellation/cleanup and surface
                    # its own timeout before the outer retry guard fires.
                    return max(self.agent_timeout, backend_timeout) + 30.0
            except Exception:  # noqa: BLE001 - fall back to the common guard
                pass
        if plan.provider == "opencode":
            return max(self.agent_timeout, OPENCODE_TIMEOUT)
        return self.agent_timeout if (plan.engine == "pyclaw" and not plan.lean) else self.timeout

    def _code_retries(self, plan: Route) -> int:
        """How many times a timed-out code turn is continued automatically.

        Code backends keep a session Freeda can pick back up, so a timeout
        continues in that session instead of silently re-running from scratch.
        """
        if plan.name != "code" or OPENCODE_RETRIES < 1:
            return 0
        try:
            import code_backend
            return OPENCODE_RETRIES if code_backend.backend() in {"opencode", "copilot", "codex"} else 0
        except Exception:  # noqa: BLE001 - never fail a turn over the retry policy
            return 0

    def _timeout_retries(self, plan: Route) -> int:
        """Return the common timeout retry budget regardless of mode/provider."""
        return OPENCODE_RETRIES

    def _track_timeout_events(self, on_event):
        """Retain visible streamed text so every route can resume with context."""
        def emit(kind: str, payload: dict[str, Any]) -> None:
            if kind == "text":
                text = str((payload or {}).get("text") or "")
                if text:
                    with self._timeout_stream_lock:
                        self._timeout_streamed.append(text)
            if on_event is not None:
                try:
                    on_event(kind, payload)
                except Exception:
                    pass
        return emit

    @staticmethod
    def _timeout_continuation(resume: dict[str, Any]) -> str:
        original = str(resume.get("prompt") or "").strip()
        partial = str(resume.get("partial") or "").strip()
        parts = [CODE_CONTINUE]
        if original:
            parts.append("Original user request:\n" + original[-12_000:])
        if partial:
            parts.append("Partial answer already produced:\n" + partial[-12_000:])
        return "\n\n".join(parts)

    def _queue_timeout_resume(self, timeout: float, on_event=None) -> None:
        with self._timeout_stream_lock:
            partial = "".join(self._timeout_streamed)
        self._timeout_resume = {
            "provider": self._current_turn_provider,
            "session": self._current_turn_session,
            "prompt": self._current_turn_prompt,
            "partial": partial,
        }
        _emitter(on_event)(
            "notice", tone="warn", icon="refresh-cw",
            label="Request timed out — continuing",
            detail=f"continuing the same turn after {timeout:.0f}s",
        )

    def _queue_resume(self, plan: Route, timeout: float, on_event=None) -> None:
        """Continue through a backend-native session or the active chat session."""
        provider = self._current_turn_provider
        if plan.name == "code" or (provider is not None and self._is_opencode(provider)):
            with self._timeout_stream_lock:
                self._code_streamed = list(self._timeout_streamed)
            self._queue_code_resume(timeout, on_event)
        else:
            self._queue_timeout_resume(timeout, on_event)

    def _is_timeout_failure(self, exc: BaseException) -> bool:
        """True for the outer guard timeout and a backend-reported timeout."""
        if isinstance(exc, (TimeoutError, asyncio.TimeoutError,
                            concurrent.futures.TimeoutError)):
            return True
        try:
            import brains
            return brains.classify_error(exc) == "timeout"
        except Exception:  # noqa: BLE001
            return False

    def _begin_code_turn(self, plan: Route) -> None:
        """Forget the last turn's session before a new code request."""
        if plan.name != "code":
            return
        self._code_resume = None
        self._code_session = ""
        self._code_streamed = []
        self._code_user_record = ""
        self._code_user_recorded = False
        # Pin the conversation for the whole turn: the retry below re-enters the
        # runner, and another surface adopting a session must not move this
        # turn's reply into a different conversation.
        self._code_turn_conv = self._resolve_code_conversation()

    @staticmethod
    def _code_continuation(resume: dict[str, Any]) -> str:
        """Prompt a persistent backend session to continue an interrupted turn."""
        partial = str(resume.get("partial") or "").strip()
        if partial:
            return CODE_CONTINUE + "\n\nPartial answer already produced:\n" + partial[-12_000:]
        return CODE_CONTINUE

    def _code_emit(self, emit, kind: str, payload: dict[str, Any]) -> None:
        """Forward code-backend events while retaining text for a timeout retry."""
        if kind == "text":
            text = str(payload.get("text") or "")
            if text:
                self._code_streamed.append(text)
        emit(kind, **payload)

    def _queue_code_resume(self, timeout: float, on_event=None) -> None:
        """Line up the automatic continuation of a timed-out code turn.

        The session id and the text streamed so far are handed to the next
        attempt, so it neither restarts the work nor loses what was written.
        """
        self._code_resume = {
            "session": self._code_session,
            "partial": "".join(self._code_streamed),
            "record": self._code_user_record,
        }
        _emitter(on_event)(
            "notice", tone="warn", icon="refresh-cw",
            label="Request timed out — continuing",
            detail=f"carried on in the same session after {timeout:.0f}s",
        )

    async def _run_chat(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                        modes: set[str], on_event,
                        ephemeral: bool = False,
                        use_tools: Optional[bool] = None,
                        tier: Optional[str] = None) -> dict[str, Any]:
        """Run a turn, rotating through a brain's chain on provider failures.

        The chain head is tried first. A token-limit / auth / server failure
        cools that candidate, promotes the next viable one, and writes the
        winner back into ``pyclaw.json`` / ``opencode.json`` so the switch
        sticks for later turns. With no ``brains`` block (or a single
        candidate) this is exactly the old single-shot behaviour.

        ``tier`` pins the turn to an explicit brain/tier (background chores use
        ``utility``); it is threaded through every re-resolution so the chain
        cannot fall back to the chat mode's tier mid-turn.
        """
        plan = self._resolve(modes, use_tools, text=self._last_user(messages),
                             tier=tier)
        if self._timeout_resume and plan.name != "code":
            resume_provider = self._timeout_resume.get("provider")
            if resume_provider is not None:
                self._forced_provider = resume_provider
            try:
                return await self._run_chat_once(messages, max_tokens, modes, on_event,
                                                 ephemeral=ephemeral, use_tools=use_tools,
                                                 tier=tier)
            finally:
                self._forced_provider = None
        mod = _load_brains()
        brain = plan.brain
        candidates: list[Any] = []
        if mod is not None and brain:
            try:
                candidates = mod.chain(brain)
            except Exception:  # noqa: BLE001 - a broken chain never breaks a turn
                candidates = []
        if not candidates:
            return await self._run_chat_once(messages, max_tokens, modes, on_event,
                                             ephemeral=ephemeral, use_tools=use_tools,
                                             tier=tier)

        # Start the turn from live usage figures: the pool filters on them, and
        # ``freeda brain`` is otherwise the only thing that refreshes them. The
        # reader re-probes only keys older than its TTL, so this costs a handful
        # of cheap requests at most once per few minutes -- and never holds the
        # turn up for long.
        try:
            await asyncio.wait_for(
                asyncio.to_thread(mod.refresh_usage, candidates), timeout=8)
        except Exception:  # noqa: BLE001 - a refresh never breaks a turn
            pass

        emit = _emitter(on_event)
        if not ephemeral:
            self._failover = {}
        # Walk the chain in the order ``brains.order`` reports, so the model a
        # caller displays as "next" is the one this turn actually tries first.
        try:
            ordered = mod.order(brain, candidates)
        except Exception:  # noqa: BLE001 - a broken chain never breaks a turn
            ordered = list(candidates)
        if not ordered:
            ordered = list(candidates)

        # Do not spend the turn on keys the pool already knows are dry: a
        # TokenHarbor key at 100% or an OpenRouter key whose free counter is
        # spent cannot answer. When that leaves nothing, report the soonest
        # recovery instead of walking the whole pool to the same wall.
        usable = [c for c in ordered if not _known_dry(mod, c)]
        if ordered and not usable:
            try:
                message = mod.exhausted_message(brain)
            except Exception:  # noqa: BLE001 - a hint never blocks the report
                message = f"Every {brain} key is out of quota or cooling down"
            raise APIError(message)
        if usable:
            ordered = usable

        # Cost cap (opt-in): if the tier's cheapest priced candidate would spend
        # more than the configured per-turn budget, ask first. Inert with no
        # budget or no prices; code/OpenCode turns cost from their own ledger,
        # so they are left alone.
        if not ephemeral and plan.provider != "opencode":
            mod_cost = _load_cost()
            if mod_cost is not None:
                try:
                    decision = await asyncio.to_thread(
                        mod_cost.gate, brain, messages, max_tokens)
                except Exception as exc:  # noqa: BLE001 - a broken cap is not fatal
                    self._log(f"[freeda] cost cap skipped: "
                              f"{type(exc).__name__}: {exc}")
                    decision = None
                if decision and decision.get("asked") and decision.get("allowed"):
                    self._log(f"[freeda] over budget approved: "
                              f"${decision.get('usd', 0.0):.4f} on "
                              f"{decision.get('provider')}/{decision.get('model')}")
                if decision and not decision.get("allowed", True):
                    raise APIError(decision.get("message")
                                   or f"{brain} turn cancelled: over budget")

        tried: list[str] = []
        timeouts = 0
        last_exc: Optional[BaseException] = None
        pending = list(ordered)
        try:
            while pending:
                # Re-consult health before every attempt: a key that is cooling
                # or recorded dry is skipped without spending a request, and the
                # best known-good candidate is promoted ahead of an unknown one.
                if tried:
                    try:
                        nxt = mod.next_available(brain, exclude=tried)
                    except Exception:  # noqa: BLE001
                        nxt = None
                    if nxt is not None:
                        pending = [nxt] + [c for c in pending if c.id != nxt.id]
                cand = pending.pop(0)
                if cand.id in tried:
                    continue
                tried.append(cand.id)

                # Proactive check: the provider's daily budget is already gone.
                try:
                    spent = mod.limit_reached(cand)
                except Exception:  # noqa: BLE001
                    spent = False
                if spent:
                    try:
                        mod.report_failure(brain, cand, "rate_limit",
                                           "daily token budget reached")
                    except Exception:  # noqa: BLE001
                        pass
                    self._log(f"[freeda] {cand.label}: daily token budget reached; "
                              "rotating to the next candidate.")
                    continue

                # Tell the UI which model this turn will use before checking or
                # sending it, so even a proactive budget skip moves the label
                # to the next attempted candidate. Code mode has its own UI.
                if not ephemeral and brain != "code":
                    emit("brain_model", brain=brain, provider=cand.provider,
                         model=cand.model, label=cand.label, srv=cand.endpoint)
                self._forced_provider = self._candidate_provider(cand, brain)
                if self._forced_provider.name == "opencode":
                    try:
                        mod.sync_opencode(cand)
                    except Exception as sync_exc:  # noqa: BLE001
                        self._log(f"[freeda] could not write {cand.label} to "
                                  f"opencode.json: {sync_exc}")
                if len(tried) > 1:
                    emit("brain_switch", brain=brain, provider=cand.provider,
                         model=cand.model, label=cand.label)
                    self._log(f"[freeda] {brain} brain -> {cand.label}")
                    if not ephemeral:
                        resuming = (self._failover.get("continue")
                                    or self._failover.get("opencode_session"))
                        emit("notice", tone="info", icon="refresh-cw",
                             label=f"Switched to {cand.label}",
                             detail=("continuing this turn" if resuming
                                     else "retrying this turn"))

                try:
                    result = await self._run_chat_once(
                        messages, max_tokens, modes, on_event,
                        ephemeral=ephemeral, use_tools=use_tools, tier=tier)
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - decide by category
                    try:
                        category = mod.classify_error(exc)
                    except Exception:  # noqa: BLE001
                        category = "unknown"
                    last_exc = exc
                    if category == "local_backend":
                        # OpenCode failed before the request reached a model.
                        # Do not cool down this candidate or churn through the
                        # provider chain for an error keys cannot repair.
                        self._log(f"[freeda] local OpenCode failure; skipping "
                                  f"provider rotation: {str(exc)[:200]}")
                        raise
                    if category == "rate_limit" and _account_free_cap(mod, exc):
                        # The provider named an account-level free cap: every key
                        # in this provider's pool shares the allowance, so
                        # rotating to the next key cannot help. Cool this
                        # candidate, drop the rest of the provider from the turn,
                        # and fall through to a different provider when one is
                        # left instead of burning a timeout per key.
                        try:
                            mod.report_failure(brain, cand, category, str(exc))
                        except Exception:  # noqa: BLE001
                            pass
                        capped = cand.provider
                        for other in ordered:
                            if other.provider == capped and other.id not in tried:
                                tried.append(other.id)
                        pending = [c for c in pending if c.provider != capped]
                        self._log(
                            f"[freeda] {cand.label}: account-level free cap; "
                            f"not rotating {capped}'s other keys this turn.")
                        if not pending:
                            raise
                        continue
                    if category == "timeout" and plan.name == "code" \
                            and not _is_idle_stall(exc):
                        # A slow code turn is the request (or the backend), not
                        # the key. Leave this candidate's health alone and raise:
                        # the timeout guard in chat()/achat() resumes the same
                        # session, so the turn continues without switching keys.
                        self._log("[freeda] code turn timed out; keeping "
                                  f"{cand.label} and resuming: {str(exc)[:160]}")
                        raise
                    if category == "timeout" and plan.name == "code":
                        # The idle watchdog: OpenCode went quiet before its first
                        # tool, so this key never answered. Cool it and walk on
                        # instead of resuming into the same silence.
                        self._log(f"[freeda] {cand.label} went silent before any "
                                  f"output; rotating: {str(exc)[:160]}")
                    try:
                        mod.report_failure(brain, cand, category, str(exc))
                    except Exception:  # noqa: BLE001
                        pass
                    if not mod.should_rotate(category):
                        raise
                    # An idle stall is cheap (OPENCODE_IDLE_TIMEOUT, not the
                    # full cap) and means the key never answered, so walk the
                    # whole pool: each stall cools its key, and a genuinely dry
                    # one is skipped outright next turn. A full timeout is
                    # expensive, so give it one other key and then treat it as
                    # the request itself.
                    if category == "timeout" and not _is_idle_stall(exc):
                        timeouts += 1
                        if timeouts > 1:
                            raise
                    # Promote the next healthy candidate when there is one; when
                    # none is healthy yet, keep walking ``ordered`` so an early
                    # recovery (or a reset limit) still gets a chance.
                    # OpenCode candidates write their own key before each
                    # attempt (sync_opencode), so only base/think persist here.
                    nxt = (None if self._forced_provider.name == "opencode"
                           else mod.next_available(brain, exclude=tried))
                    if nxt is not None:
                        try:
                            mod.persist_active(brain, nxt)
                        except Exception as persist_exc:  # noqa: BLE001
                            self._log(f"[freeda] could not persist {brain} brain "
                                      f"switch: {persist_exc}")
                    self._log(f"[freeda] {cand.label} failed ({category}): "
                              f"{str(exc)[:160]}")
                    continue
                else:
                    try:
                        mod.report_success(brain, cand)
                    except Exception:  # noqa: BLE001
                        pass
                    return result
                finally:
                    self._forced_provider = None
        finally:
            self._forced_provider = None
            if not ephemeral:
                self._failover = {}

        if last_exc is not None:
            raise last_exc
        raise APIError(f"no usable candidate left for the {brain} brain")

    async def _run_chat_once(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                             modes: set[str], on_event,
                             ephemeral: bool = False,
                             use_tools: Optional[bool] = None,
                             tier: Optional[str] = None) -> dict[str, Any]:
        emit = _emitter(on_event)
        plan = self._resolve(modes, use_tools, text=self._last_user(messages),
                             tier=tier)
        if not ephemeral:
            # Ephemeral one-shots (widget summaries) must not race a live turn's
            # mode, which decides the tool subset for that turn.
            self._active_modes = set(modes)

        if plan.provider == "opencode":
            emit("route", label=_code_label(plan.label), route=plan.name)
            return await self._run_code(messages, plan.tools, on_event, self._opencode_provider())

        prov = self._active_provider()
        if self._is_opencode(prov):
            emit("route", label=_code_label(plan.label), route=plan.name)
            return await self._run_code(messages, plan.tools, on_event, prov)

        emit("route", label=plan.label, route=plan.name)
        return await self._run_pyclaw(messages, max_tokens, plan, on_event,
                                      ephemeral=ephemeral)

    async def _guarded(self, messages, max_tokens, modes, on_event,
                       ephemeral: bool = False,
                       use_tools: Optional[bool] = None,
                       tier: Optional[str] = None) -> dict[str, Any]:
        # The agent runs on this loop thread; set the principal inside the
        # coroutine so tools and the policy gate can read access.current().
        with access.use(getattr(self, "_turn_principal", None) or access.OWNER_LOCAL):
            return await self._guarded_body(messages, max_tokens, modes, on_event,
                                            ephemeral=ephemeral, use_tools=use_tools,
                                            tier=tier)

    async def _guarded_body(self, messages, max_tokens, modes, on_event,
                            ephemeral: bool = False,
                            use_tools: Optional[bool] = None,
                            tier: Optional[str] = None) -> dict[str, Any]:
        plan = self._resolve(modes, use_tools, text=self._last_user(messages),
                             tier=tier)
        self._turn_modes = set(modes or {"chat"})
        # A resolved non-owner principal runs in its own transcript; it must not
        # follow the desktop's shared chat or mark it seen under another's name.
        isolated = self._isolated_principal() is not None
        if (plan.engine == "pyclaw" and not plan.lean and self.persist
                and not ephemeral):
            if self._run_lock is None:
                self._run_lock = asyncio.Lock()
            async with self._run_lock:
                if plan.name == "code":
                    # Code turns live in code_backend's conversation log and
                    # are serialised per folder by code_backend.hold().
                    if self.share_role == "follow" and not isolated:
                        self.sync_shared_chat()
                    return await self._run_chat(messages, max_tokens, modes, on_event,
                                                ephemeral=ephemeral, use_tools=use_tools,
                                                tier=tier)
                shared = None if isolated else await _shared_turn_lock(_emitter(on_event))
                try:
                    if not isolated:
                        try:
                            self.sync_shared_chat()
                        except Exception as exc:  # noqa: BLE001 - sharing is best effort
                            print(f"[freeda] shared chat sync failed: {exc}", flush=True)
                    return await self._run_chat(messages, max_tokens, modes, on_event,
                                                ephemeral=ephemeral, use_tools=use_tools,
                                                tier=tier)
                finally:
                    if not isolated:
                        self._mark_shared_seen()
                        self.publish_shared_chat()
                    _release_shared_turn_lock(shared)
        if not ephemeral and self.share_role == "follow" and not isolated:
            # Code turns key their conversation off the resumed transcript.
            try:
                self.sync_shared_chat()
            except Exception as exc:  # noqa: BLE001
                print(f"[freeda] shared chat sync failed: {exc}", flush=True)
        return await self._run_chat(messages, max_tokens, modes, on_event,
                                    ephemeral=ephemeral, use_tools=use_tools,
                                    tier=tier)

    # --------------------------------------------------------------- public API
    async def achat(self, messages, max_tokens=None, use_tools=None,
                    on_event=None, modes=None, ephemeral: bool = False,
                    principal=None, tier: Optional[str] = None) -> dict[str, Any]:
        if modes is None:
            modes = {"chat"}
        if not ephemeral:
            self._active_modes = set(modes)
            # A turn starts clean: a Stop from an earlier turn must not block
            # the automatic continuation of this one.
            self._abort.clear()
        self._turn_principal = principal or access.OWNER_LOCAL
        plan = self._resolve(modes, use_tools, text=self._last_user(messages),
                             tier=tier)
        if not ephemeral:
            self._apply_turn_blocks(messages, plan)
        self._begin_code_turn(plan)
        self._timeout_resume = None
        self._timeout_streamed = []
        self._current_turn_provider = None
        self._current_turn_session = None
        self._current_turn_prompt = ""
        on_event = self._track_timeout_events(on_event)
        timeout = self._timeout_for(plan)
        retries = self._timeout_retries(plan)
        try:
            for attempt in range(retries + 1):
                future = asyncio.run_coroutine_threadsafe(
                    self._guarded(messages, max_tokens, modes, on_event,
                                  ephemeral=ephemeral, use_tools=use_tools,
                                  tier=tier),
                    _LoopThread.get().loop
                )
                try:
                    return await asyncio.wait_for(asyncio.wrap_future(future),
                                                  timeout=timeout)
                except asyncio.CancelledError:
                    future.cancel()
                    raise
                except asyncio.TimeoutError as exc:
                    future.cancel()
                    failure: BaseException = exc
                except APIError as exc:
                    if not self._is_timeout_failure(exc):
                        raise
                    failure = exc
                if attempt >= retries or self._abort.is_set():
                    if isinstance(failure, APIError):
                        raise failure
                    raise APIError(f"request timed out after {timeout:.0f}s") from failure
                self._queue_resume(plan, timeout, on_event)
            raise APIError(f"request timed out after {timeout:.0f}s")
        finally:
            # A continuation must never outlive the turn that queued it.
            self._code_resume = None
            self._code_turn_conv = ""
            self._timeout_resume = None

    def chat(self, messages, max_tokens=None, use_tools=None, on_event=None,
             modes=None, *, _plan_override=None, ephemeral: bool = False,
             principal=None, tier: Optional[str] = None) -> dict[str, Any]:
        if modes is None:
            modes = {"chat"}
        if not ephemeral:
            self._active_modes = set(modes)
        self._turn_principal = principal or access.OWNER_LOCAL
        plan = _plan_override or self._resolve(modes, use_tools,
                                              text=self._last_user(messages),
                                              tier=tier)
        loop_thread = _LoopThread.get()
        if threading.current_thread() is loop_thread.thread:
            raise APIError("chat() was called from the agent loop itself; "
                           "use `await client.achat(...)`.")
        if not ephemeral:
            self._apply_turn_blocks(messages, plan)
        abortable = not ephemeral
        if abortable:
            self._abort.clear()
        self._begin_code_turn(plan)
        self._timeout_resume = None
        self._timeout_streamed = []
        self._current_turn_provider = None
        self._current_turn_session = None
        self._current_turn_prompt = ""
        on_event = self._track_timeout_events(on_event)
        timeout = self._timeout_for(plan)
        retries = self._timeout_retries(plan)
        future: Optional[concurrent.futures.Future] = None
        try:
            for attempt in range(retries + 1):
                future = asyncio.run_coroutine_threadsafe(
                    self._guarded(messages, max_tokens, modes, on_event,
                                  ephemeral=ephemeral, use_tools=use_tools,
                                  tier=tier),
                    loop_thread.loop
                )
                if abortable:
                    self._inflight = future
                    # A Stop that arrived between scheduling and tracking must
                    # not be lost: honour it now that there is a future.
                    if self._abort.is_set():
                        future.cancel()
                try:
                    return future.result(timeout)
                except concurrent.futures.CancelledError as exc:
                    raise APIError("the request was stopped") from exc
                except concurrent.futures.TimeoutError as exc:
                    future.cancel()
                    failure: BaseException = exc
                except APIError as exc:
                    if not self._is_timeout_failure(exc):
                        raise
                    failure = exc
                if attempt >= retries or self._abort.is_set():
                    if isinstance(failure, APIError):
                        raise failure
                    raise APIError(f"request timed out after {timeout:.0f}s") from failure
                self._queue_resume(plan, timeout, on_event)
            raise APIError(f"request timed out after {timeout:.0f}s")
        finally:
            # A continuation must never outlive the turn that queued it.
            self._code_resume = None
            self._code_turn_conv = ""
            self._timeout_resume = None
            if abortable and future is not None and self._inflight is future:
                self._inflight = None

    def chat_no_think(self, messages, max_tokens: int = 200,
                      tier: Optional[str] = None) -> dict[str, Any]:
        """Lean one-shot path used for news summaries and short widgets.

        Explicitly tool-less *and* ephemeral: widget work must never be
        appended to the chat transcript, so it runs in a throwaway session
        instead of the user's conversation. Background chores pass ``tier``
        (``utility``) so they never spend a chat turn's tier.
        """
        return self.chat(messages, max_tokens=max_tokens, use_tools=False,
                         modes={"chat"}, ephemeral=True, tier=tier)

    def summarize_title(self, prompt: str, max_tokens: int = 40) -> str:
        """Return a short session title for a first prompt.

        Uses the direct streaming path, so nothing is written to any PyClaw
        session.  Raises if the provider is unreachable; callers fall back to
        :func:`freeda_sessions.heuristic_title`.
        """
        prov = self._active_provider()
        if not prov.base_url or self._is_opencode(prov):
            return ""
        messages = [
            {"role": "system", "content": TITLE_SYSTEM},
            {"role": "user",
             "content": f"Opening messages:\n\n{str(prompt)[:600]}\n\nTitle:"},
        ]
        answer, _ = self._stream_completion(messages, max_tokens,
                                            lambda *a, **k: None, prov)
        return answer.strip()

    def summarize_segment(self, transcript: str, *, model: str = "",
                          max_tokens: int = 700) -> str:
        """Compress a transcript into the structured hand-over block (Phase 5).

        Runs through the direct streaming path, so nothing is written to a
        PyClaw session, and returns the model's headed text. Raises if the
        provider is unreachable; :mod:`freeda_core.compaction` catches that and
        keeps its deterministic digest. ``model`` is honoured only when it names
        the active provider's model; the spec's ``FREEDA_COMPACT_MODEL`` routes
        here through the active chat provider.
        """
        prov = self._active_provider()
        if not prov.base_url or self._is_opencode(prov):
            raise APIError("no chat provider available for compaction")
        messages = [
            {"role": "system", "content": COMPACT_SYSTEM},
            {"role": "user",
             "content": f"Transcript:\n\n{str(transcript)[:24000]}\n\nHand-over:"},
        ]
        answer, _ = self._stream_completion(messages, max_tokens,
                                            lambda *a, **k: None, prov)
        return answer.strip()


    def _maybe_title(self, session: Any) -> None:
        """Name the transcript from its first prompt (once, in the background)."""
        raw = getattr(session, "path", None)
        if raw is None:
            return
        path = Path(raw)
        if str(path) == "/dev/null" or not path.is_file():
            return

        def work() -> None:
            try:
                import freeda_sessions

                freeda_sessions.ensure_title(path, client=self)
            except Exception as exc:
                print(f"[freeda] session title failed: {type(exc).__name__}: {exc}",
                      flush=True)

        threading.Thread(target=work, name="freeda-session-title", daemon=True).start()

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
        result = self.chat(messages, use_tools=False, ephemeral=True)
        return self._message_content(result["choices"][0]["message"])
