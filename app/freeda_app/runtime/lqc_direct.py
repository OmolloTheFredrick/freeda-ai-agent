"""Direct-completion path: streaming, payload construction and usage recording.
Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import json
import asyncio
import os
import re
import threading
import time
import traceback
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


def _stream_completion(self, messages: list[dict[str, str]], max_tokens: int,
                       emit, prov: _facade()._Provider) -> tuple[str, bool]:
    fa = _facade()._agent()
    body = json.dumps({
        "model": prov.model,
        "messages": messages,
        "temperature": self.temperature,
        "max_tokens": max_tokens,
        "stream": True,
        **_facade()._no_think_body(prov.base_url),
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
                    if _facade()._handle_rate_limit(error, prov.name, prov.model, emit=emit):
                        raise _facade()._rate_limit_error(prov.name, prov.model, error) from error
                    raise _facade().APIError(str(chunk["error"]))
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
            _facade()._handle_rate_limit(exc, prov.name, prov.model, emit=emit)
            raise _facade()._rate_limit_error(
                prov.name, prov.model, exc,
                prefix=f"{prov.name} rate limited (HTTP 429).") from exc
        detail = exc.read().decode("utf-8", errors="replace")[:400]
        raise _facade().APIError(f"{prov.name} HTTP {exc.code}: {detail}") from exc
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise _facade().APIError(
            f"Could not reach {prov.name} at {prov.base_url}. "
            "Check the server and the baseUrl in pyclaw.json."
        ) from exc
    answer += filt.end_segment()
    return _facade()._strip_fake_tool_calls(answer.strip()), field_reasoning or filt.reasoning_segments > 0


def _run_direct(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                on_event) -> dict[str, Any]:
    emit = _facade()._emitter(on_event)
    prov = self._active_provider()
    caller_system, flat_prompt = self._split_messages(messages)
    caller_system = self._noted(caller_system, prov.name, prov.model)
    user_text = self._last_user(messages) or flat_prompt

    if self._is_opencode(prov):
        fa = _facade()._agent()
        session = fa.SessionManager.in_memory()
        model_config = self._model_config(prov, agent_mode=False)
        started = time.monotonic()
        try:
            answer = asyncio.run(fa.chat(prompt=user_text, session=session,
                                         tools=[], model=model_config, debug=False))
        except Exception as exc:
            if _facade()._handle_rate_limit(exc, prov.name, prov.model, emit=emit):
                raise _facade()._rate_limit_error(prov.name, prov.model, exc) from exc
            raise
        answer = _facade()._strip_fake_tool_calls(answer)
        if on_event is not None and answer:
            try:
                on_event("text", {"text": answer})
            except Exception:
                pass
        self._check_answer(answer, None)
        elapsed = max(0.0, time.monotonic() - started)
        out_tokens = _facade()._estimate_tokens(answer)
        context = _facade().context_info(prov.name, prov.model,
                               out_tokens + _facade()._estimate_tokens(user_text),
                               tps=_facade().tokens_per_second(out_tokens, elapsed),
                               elapsed=elapsed)
        return self._payload(answer, _facade()._LEAN_ROUTE, prov, [], "", context=context)

    if not prov.base_url:
        raise _facade().APIError(
            f"Provider '{prov.name}' has no baseUrl in ~/.pyclaw/pyclaw.json. "
            "Run `pyclaw-use <provider>`."
        )

    self._resolve_model()

    system_text = caller_system
    convo: list[dict[str, str]] = [
        {"role": "system", "content": system_text + _facade().NO_TOOLS_NOTICE},
        {"role": "user", "content": user_text},
    ]

    budget = max_tokens if max_tokens is not None else _facade().DIRECT_MAX_TOKENS
    answer, seen = "", False
    started = time.monotonic()
    for attempt in range(2):
        if attempt:
            budget = min(max(budget * 2, 4096), 8192)
            self._log(f"[freeda] retrying with max_tokens={budget}")
        answer, seen = self._stream_completion(convo, budget, emit, prov)
        if answer and not _facade()._is_reasoning_leak(answer):
            break
    self._check_answer(answer, None)
    self._reasoning_tip(seen)

    elapsed = max(0.0, time.monotonic() - started)
    out_tokens = _facade()._estimate_tokens(answer)
    used = _facade()._estimate_tokens(system_text) + _facade()._estimate_tokens(user_text) + out_tokens
    context = _facade().context_info(prov.name, prov.model, used,
                           tps=_facade().tokens_per_second(out_tokens, elapsed),
                           elapsed=elapsed)
    self._record_usage(prov, _facade()._LEAN_ROUTE, "direct", self._direct_usage, context,
                       answer, f"{system_text}\n\n{user_text}")
    return self._payload(answer, _facade()._LEAN_ROUTE, prov, [], "", context=context)


def _record_usage(self, prov: _facade()._Provider, plan: _facade().Route, session_id: str,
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
        _facade().usage_metrics.record_turn(source=self.usage_source, session=session_id,
                                  provider=prov.name, model=prov.model, usage=usage,
                                  context=context, prompt_text=prompt_text,
                                  answer=answer, route=plan.name, title=title)
    except Exception as exc:  # noqa: BLE001 - never break a turn over metrics
        print(f"[freeda] could not record usage: {type(exc).__name__}: {exc}", flush=True)


def clear_direct_history(self) -> None:
    with self._direct_lock:
        self._direct_history.clear()


def _check_answer(self, answer: str, error: Optional[str]) -> None:
    if answer and not _facade()._is_reasoning_leak(answer):
        return
    if error:
        raise _facade().APIError(error)
    if answer:
        raise _facade().APIError(
            "The model used its whole token budget on reasoning. Turn thinking "
            "off in the server, set FREEDA_THINK_MODE=stream, or raise "
            "FREEDA_MAX_TOKENS."
        )
    raise _facade().APIError(
        "The model returned no assistant text. Run agent.py with "
        "FREEDA_DEBUG=1 to inspect the event payloads."
    )


def _save_prompt_details(session: Any, detail: dict[str, Any]) -> None:
    """Persist the effective prompt beside the transcript, anchored to its user turn."""
    path = getattr(session, "path", None)
    if not path or not detail:
        return
    try:
        from freeda_app.runtime import freeda_sessions
        from freeda_app.runtime import prompt_store

        anchor = ""
        for entry in freeda_sessions._entries(Path(path)):
            message = entry.get("message") or {}
            if entry.get("type") == "message" and message.get("role") == "user":
                anchor = str(entry.get("id") or "")
        if anchor:
            prompt_store.append(Path(path).stem, anchor, detail)
    except Exception as exc:  # noqa: BLE001 - prompt capture cannot break a turn
        print(f"[freeda] could not save prompt details: {type(exc).__name__}", flush=True)


def _save_reasoning(session: Any, segments: list[dict[str, Any]]) -> None:
    """Keep this turn's reasoning beside the transcript for past sessions."""
    path = getattr(session, "path", None)
    if not path or not any(str(s.get("text") or "").strip() for s in segments):
        return
    try:
        from freeda_app.runtime import freeda_sessions
        from freeda_app.runtime import reasoning_store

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


def _payload(self, answer: str, plan: _facade().Route, prov: _facade()._Provider,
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
    from freeda_app.runtime import context as ctx
    mod = _facade()._load_router()
    if mod is None:
        return ctx.brain_for_modes(modes)
    try:
        return mod.choose_tier(
            modes, text=text or self._last_turn_text,
            prior_failures=self._consecutive_tool_failures)
    except Exception:  # noqa: BLE001 - routing never breaks a turn
        return ctx.brain_for_modes(modes)

