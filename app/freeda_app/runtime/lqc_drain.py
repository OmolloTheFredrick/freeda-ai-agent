"""Streaming drain loops with image attachment handling.
Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import json
import os
import asyncio
import re
import time
import traceback
from pathlib import Path
from typing import Any, AsyncIterator, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


async def _drain_with_images(self, *, prompt, session, on_event,
                             progress: dict[str, Any], **kwargs) -> dict[str, Any]:
    """``_drain``, showing attached images to the model when it can see them.

    A model that rejects image input before doing anything gets the turn
    again as text (attachment paths, inlined text and a short note).
    """
    send = _facade()._vision_prompt(prompt)
    if send is prompt:
        return await self._drain(prompt=prompt, session=session, on_event=on_event,
                                 progress=progress, **kwargs)
    mark = _facade()._transcript_mark(session)
    held: list[tuple[str, Any]] = []

    def hold_errors(kind: str, payload: Any) -> None:
        # A refusal of the images is retried, so do not show it as an error yet.
        if kind == "error":
            held.append((kind, payload))
        elif on_event is not None:
            on_event(kind, payload)

    error = ""
    try:
        with _facade()._text_only_transcript(session, prompt):
            result = await self._drain(prompt=send, session=session, on_event=hold_errors,
                                       progress=progress, **kwargs)
        error = "" if result.get("answer") else str(result.get("error") or "")
    except _facade().APIError as exc:
        result, error = {}, str(exc)
    rejected = (error and _facade()._IMAGE_REJECTED_RE.search(error)
                and not progress.get("tools") and not progress.get("text"))
    if not rejected:
        for kind, payload in held:
            if on_event is not None:
                on_event(kind, payload)
        if not result:
            raise _facade().APIError(error)
        return result
    self._log(f"[freeda] model refused the images, retrying as text: {error[:160]}")
    _facade()._transcript_rewind(session, mark)
    _facade()._emitter(on_event)("notice", tone="warn", icon="image-off", label="This model can't see images",
                       detail="Sending the attachments as text instead.")
    return await self._drain(prompt=prompt + _facade().IMAGES_UNSEEN_NOTE, session=session,
                             on_event=on_event, progress=progress, **kwargs)


async def _drain(self, *, prompt, session, model_config, system_prompt,
                 tools, max_turns, on_event,
                 progress: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    fa = _facade()._agent()
    emit = _facade()._emitter(on_event)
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
                    _facade().usage_metrics.add_usage(turn_usage, event_usage)
                    gen_tokens += int(event_usage.get("output_tokens") or 0)
                    if gen_started is not None:
                        gen_seconds += max(0.0, time.monotonic() - gen_started)
                gen_started = None
    except _facade().APIError:
        raise
    except asyncio.CancelledError:
        raise
    except Exception as exc:
        provider = getattr(model_config, "provider", "") or "pyclaw"
        model = getattr(model_config, "model_id", "") or "unknown"
        if _facade()._handle_rate_limit(exc, provider, model, emit=emit):
            raise _facade()._rate_limit_error(provider, model, exc) from exc
        raise _facade().APIError(f"PyClaw request failed ({type(exc).__name__}): {exc}") from exc

    close_segment()
    answer = _facade()._strip_fake_tool_calls((segments[-1] if segments else (final_text or "")).strip())
    return {"answer": answer, "tools": tool_calls, "error": last_error,
            "tool_errors": tool_errors, "usage": usage, "turn_usage": turn_usage,
            "gen_tokens": gen_tokens, "gen_seconds": gen_seconds,
            "reasoning_seen": filt.reasoning_segments > 0, "reasoning": reasoning}


def _code_conversation(self) -> str:
    """The conversation this code turn belongs to.

    Pinned for the turn (see :meth:`_begin_code_turn`), so a timeout retry
    or a backend switch mid-turn cannot move the reply into a different
    Freeda conversation than the one the turn started in.
    """
    return self._code_turn_conv or self._resolve_code_conversation()


def _resolve_code_conversation(self) -> str:
    """The live current conversation: a resumed chat pin, else the backend's."""
    from freeda_app.runtime import code_backend
    with self._session_lock:
        resumed = self._resumed
    return f"resume:{resumed}" if resumed is not None else code_backend.conversation()


async def _run_code(self, messages: list[dict[str, Any]], use_tools: bool,
                    on_event, provider: _facade()._Provider) -> dict[str, Any]:
    """Code mode: dispatch to the selected backend's CodingAgent adapter.

    Phase C1: the three inline paths (``_run_opencode``/``_run_codex``/
    ``_run_copilot``) moved to :mod:`freeda_core.coding_agents` unchanged.
    The result dict is byte-identical to what the inline path returned.
    """
    self._current_turn_provider = provider
    from freeda_app.runtime import code_backend

    from freeda_core import coding_agents

    # C1 defines and reads FREEDA_CODE_NATIVE; nothing branches on it yet.
    coding_agents.code_native()
    task = coding_agents.CodeTask(
        messages=messages, on_event=on_event, use_tools=use_tools,
        provider=provider, host=self)
    adapter = coding_agents.adapter_for(code_backend.backend(), self)
    return (await adapter.run(task)).payload

