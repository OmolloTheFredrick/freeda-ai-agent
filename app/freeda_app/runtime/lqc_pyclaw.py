"""The pyclaw agent-loop runner. Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import json
import asyncio
import os
import re
import threading
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


async def _run_pyclaw(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                      plan: _facade().Route, on_event,
                      ephemeral: bool = False) -> dict[str, Any]:
    fa = _facade()._agent()
    loop = asyncio.get_running_loop()
    prov = self._provider_for_route(plan)

    if plan.name == "code" and _facade()._code_native():
        # §22 C2: a native code turn's sub-agent events go to this turn's
        # emitter, tagged with parent_call_id/agent/child_session by
        # code_task_tools. With the flag off a code turn is OpenCode's and
        # nothing consumes this, so the flag-0 path stays untouched.
        self._code_task_emit = on_event

    if self._is_opencode(prov):
        return await self._run_code(messages, plan.tools, on_event, prov)

    resume = self._timeout_resume
    if resume:
        self._timeout_resume = None

    if not prov.base_url:
        raise _facade().APIError(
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
        from freeda_app.runtime import context as ctx
        combined = ctx.combined_tools(self._active_modes)
        if combined is not None:
            combined_set = set(combined)
            tools = [t for t in tools if t.name in combined_set]
        # Principal _facade().policy gate (Phase 1). Compatibility mode allows the
        # owner everything, so this is a no-op until _facade().access.toml exists.
        allowed, _blocked = _facade().policy.filter_tools(
            tools, mode=self._dominant_mode(self._active_modes),
            principal=_facade().access.current(), config=_facade().access.load_config())
        allowed_set = set(allowed)
        tools = [t for t in tools if t.name in allowed_set]
        names = {t.name for t in tools}
        system = fa.build_system_prompt(tools)
        identity = _facade()._identity_block(getattr(self, "_turn_principal", None))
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
        identity = _facade()._identity_block(getattr(self, "_turn_principal", None))
        if identity:
            base_system = identity + base_system
        if plan.lean:
            system = base_system
        else:
            system = base_system + _facade().NO_TOOLS_NOTICE

    if persistent and self.persist:
        session = (resume.get("session") if resume and resume.get("session") is not None
                   else self._get_session(prov.name))
        if plan.tools:
            # Tools are available this turn, so any earlier "I have no
            # tools" claim in the transcript is now false and only serves
            # to anchor the model. Clear it before running.
            _facade()._drop_stale_no_tool_claims(session)
        prompt = user_text
        if self._failover.get("continue"):
            # The previous key ran tools for this turn before failing; they
            # are in the transcript, so pick the work up instead of redoing it.
            prompt = _facade().FAILOVER_CONTINUE
    else:
        session = (resume.get("session") if resume and resume.get("session") is not None
                   else fa.SessionManager.in_memory())
        prompt = user_text if resume else flat_prompt

    if resume:
        if resume.get("session") is not None:
            prompt = self._timeout_continuation(resume)
        else:
            prompt = str(resume.get("prompt") or user_text)
    prompt_detail: dict[str, Any] = {}
    if callable(on_event):
        try:
            from freeda_core import inject as _prompt_inject
            from freeda_app.runtime import attachments as _prompt_attachments
            visible_prompt, _prompt_files = _prompt_attachments.split(user_text)
            authored_prompt = _prompt_inject.request(visible_prompt)
            prompt_at = visible_prompt.find(authored_prompt) if authored_prompt else -1
            injected_prompt = ((visible_prompt[:prompt_at] +
                                visible_prompt[prompt_at + len(authored_prompt):]).strip()
                               if prompt_at >= 0 else "")
            prompt_detail = {
                "system_prompt": str(system or ""),
                "system_label": "Effective system prompt for this model call",
                "system_note": f"Provider: {prov.name} · Model: {prov.model}",
                "injected_prompt": injected_prompt,
            }
            on_event("prompt_details", prompt_detail)
        except Exception:  # noqa: BLE001 - prompt inspection must never break a turn
            pass
    max_turns = 1 if plan.lean else None
    mark = _facade()._transcript_mark(session) if persistent and self.persist else None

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
            if result["answer"] and not _facade()._is_reasoning_leak(result["answer"]):
                break

        answer = result["answer"]
        self._check_answer(answer, result["error"])
    except _facade().APIError:
        if mark is not None:
            if progress.get("tools"):
                self._failover["continue"] = True
            else:
                # Nothing ran: take the prompt back out of the transcript so
                # the next key gets the turn once, not twice.
                _facade()._transcript_rewind(session, mark)
        if persistent and self.persist and progress.get("tools"):
            self._save_prompt_details(session, prompt_detail)
        raise
    if resume and resume.get("session") is not None:
        carry = str(resume.get("partial") or "")
        if carry:
            answer = carry + ("\n\n" if answer else "") + answer
    # A failed tool must not be reported as success. The prompt asks for
    # this, but a small local model often ignores it, so back it up.
    notice = _facade()._tool_failure_notice(result.get("tool_errors"))
    if notice and not _facade()._mentions_failure(answer):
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
        self._save_prompt_details(session, prompt_detail)
        self._save_reasoning(session, result.get("reasoning") or [])

    # Context-window usage. The provider reports real tokens when it can;
    # otherwise fall back to the session's own estimate so the workspace
    # gauge is never silently empty.
    usage = result.get("usage") if isinstance(result.get("usage"), dict) else None
    used = _facade()._usage_total(usage)
    if not used and persistent:
        try:
            used = int(session.estimate_tokens())
        except Exception:
            used = 0
    if not used:
        used = _facade()._estimate_tokens(f"{system}\n\n{prompt}")

    # Throughput. Prefer the summed per-response generation time (excludes
    # tool latency); fall back to the whole call when no response streamed
    # a measurement.
    call_elapsed = max(0.0, time.monotonic() - call_started)
    gen_tokens = int(result.get("gen_tokens") or 0)
    gen_seconds = float(result.get("gen_seconds") or 0.0)
    out_tokens = int((usage or {}).get("output_tokens") or 0)
    measured: Optional[float]
    if gen_tokens and gen_seconds > 0:
        tps = _facade().tokens_per_second(gen_tokens, gen_seconds)
        measured = round(gen_seconds, 2)
    elif (gen_tokens or out_tokens) and call_elapsed > 0:
        tps = _facade().tokens_per_second(gen_tokens or out_tokens, call_elapsed)
        measured = round(call_elapsed, 2)
    else:
        tps, measured = 0.0, None
    context = _facade().context_info(prov.name, prov.model, used, tps=tps, elapsed=measured)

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

