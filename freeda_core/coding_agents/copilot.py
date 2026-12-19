"""Phase C1: the Copilot coding agent.

The turn orchestration that used to live inline in
:meth:`local_qwen_client.LocalLMClient._run_copilot` -- moved here verbatim, so
every rule it enforced (timeouts, retries, timeout carry-over, account rotation,
usage recording, hand-off, event normalization) is unchanged. The host
(``LocalLMClient``) still owns the per-turn state.
"""
from __future__ import annotations

import asyncio
import json
import os
import time
from typing import Any

from freeda_app.runtime import local_qwen_client as lqc
from freeda_app.runtime import usage_metrics
from freeda_app.runtime.context_utils import context_info, estimate_tokens as _estimate_tokens, tokens_per_second

from .base import (Capabilities, CodeResult, CodeTask, stamp_events,
                   status_extra)


CAPABILITIES = Capabilities(name="copilot", streams=True, tools=True,
                            resumable=True, permission_prompts=True,
                            reports_usage=True, injects_recall=False)


class CopilotAgent:
    """The Copilot backend, wrapping ``copilot_agent.CopilotCodeAgent``."""

    name = "copilot"

    def __init__(self, host: Any) -> None:
        self._host = host
        #: C3: the in-flight ``submit`` future, so ``cancel()`` can stop it
        #: directly (the host's ``abort()`` only interrupts an OpenCode session).
        self._future: Any = None

    def capabilities(self) -> Capabilities:
        return CAPABILITIES

    def cancel(self) -> bool:
        future = self._future
        if future is not None:
            try:
                future.cancel()             # Copilot's _run sends session.abort()
                return True
            except Exception:  # noqa: BLE001 - fall through to the host abort
                pass
        return bool(self._host.abort())

    async def run(self, task: CodeTask, on_event: Any = None) -> CodeResult:
        host = task.host or self._host
        messages = task.messages
        if on_event is None:
            on_event = task.on_event
        on_event = stamp_events(
            on_event, parent_call_id=task.parent_call_id,
            agent=task.agent, child_session=task.child_session)
        """One code-mode turn on GitHub Copilot, in the selected project folder."""
        from freeda_app.runtime import code_backend
        from freeda_app.runtime import copilot_agent
        if not copilot_agent.available():
            raise lqc.APIError("GitHub Copilot is not installed: pip install github-copilot-sdk")
        fa = lqc._agent()
        caller_system, flat_prompt = host._split_messages(messages)
        raw_text = host._last_user(messages) or flat_prompt
        # Record the owner's own words, not the retrieval block appended for
        # the model; otherwise the block is persisted and replayed.
        from freeda_core import inject as _inject
        record_text = _inject.request(raw_text)
        user_text, files = fa.split_attachments(raw_text)
        carry = ""
        if not host._code_resume:
            host._code_user_record = record_text
        else:
            resume = host._code_resume
            host._code_resume = None
            carry = str(resume.get("partial") or "")
            user_text = host._code_continuation(resume)
            raw_text = str(resume.get("record") or raw_text)
            record_text = _inject.request(raw_text)
        settings = code_backend.settings()
        folder = task.cwd or code_backend.workdir()
        model = str(settings.get("copilot_model") or "")
        emit = lqc._emitter(on_event)
        preamble = "\n\n".join(p for p in (host._noted(caller_system, "GitHub Copilot",
                                                      model or "auto"), lqc.OPENCODE_SYSTEM) if p)
        try:
            injected = code_backend.handoff(host._code_conversation(), "copilot")[0]
        except Exception:
            injected = ""
        prompt_details = {"system_prompt": preamble,
                          "system_label": "Effective system instructions for Copilot",
                          "system_note": f"Copilot · {model or 'auto'}",
                          "injected_prompt": injected}
        emit("prompt_details", **prompt_details)
        cp = copilot_agent.agent()
        started = time.monotonic()
        # C3: the narrowed grant and the per-task cost cap. `grant=None` keeps
        # the flag-0 path (no grant consulted, no cap).
        grant = task.grant
        async with code_backend.hold(folder, lqc._lock_owner("Copilot"), lqc._waiting_notice(emit)):
            future = cp.submit(user_text, cwd=folder, conversation=host._code_conversation(),
                               model=model, emit=lambda kind, payload: host._code_emit(emit, kind, payload),
                               files=files, preamble=preamble, record=record_text,
                               grant=grant, max_cost=float(task.max_cost or 0),
                               approved_tools=tuple(task.approved_tools or ()))
            self._future = future
            try:
                result = await asyncio.wrap_future(future)
            except asyncio.CancelledError:
                future.cancel()
                code_backend.append_turn(host._code_conversation(), "copilot", "user", record_text,
                                        prompt_details=prompt_details)
                raise
            except Exception as exc:
                code_backend.append_turn(host._code_conversation(), "copilot", "user", record_text,
                                        prompt_details=prompt_details)
                raise lqc.APIError(f"Copilot request failed: {exc}") from exc
            finally:
                self._future = None
        code_backend.set_prompt_details(host._code_conversation(), "copilot", record_text, prompt_details)
        continued_text = str(result.get("text") or "").strip()
        answer = lqc._strip_fake_tool_calls((carry + ("\n\n" if carry and continued_text else "") +
                                         continued_text).strip())
        if (result.get("error") and not answer
                and not (result.get("limit") or result.get("needs_approval"))):
            raise lqc.APIError(str(result["error"]))
        used_model = str(result.get("model") or model or "auto")
        usage = result.get("usage") or {}
        win = result.get("context") or {}
        elapsed = max(0.0, time.monotonic() - started)
        out_tokens = int(usage.get("output_tokens") or 0) or _estimate_tokens(answer)
        used = int(win.get("used") or 0) or (_estimate_tokens(user_text) + out_tokens)
        if win.get("limit"):
            # Copilot reports the session's real window; remember it per model.
            from freeda_app.runtime import context_utils
            context_utils.CONTEXT_WINDOWS.setdefault("copilot", {})[used_model] = int(win["limit"])
        context = context_info("copilot", used_model, used,
                               tps=tokens_per_second(out_tokens, elapsed), elapsed=elapsed)
        session_id = str(result.get("session") or "")
        if session_id:
            host.last_usage_session = session_id
            host.last_usage_source = "copilot"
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
        return CodeResult({
            "id": session_id, "object": "chat.completion", "model": used_model,
            "choices": [{"index": 0, "message": {"role": "assistant", "content": answer},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": used}, "_context": context,
            "tools_used": list(result.get("tools") or []), "route": "copilot",
            "provider": "copilot", "cwd": folder,
            **status_extra(grant, result),
        }, backend="copilot")
