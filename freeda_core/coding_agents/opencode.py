"""Phase C1: the OpenCode coding agent.

The turn orchestration that used to live inline in
:meth:`local_qwen_client.LocalLMClient._run_opencode` -- moved here verbatim, so
every rule it enforced (timeouts, retries, timeout carry-over, account rotation,
usage recording, hand-off, event normalization) is unchanged. The host
(``LocalLMClient``) still owns the per-turn state.
"""
from __future__ import annotations

import asyncio
import contextlib
import json
import os
import time
from typing import Any

from freeda_app.runtime import local_qwen_client as lqc
from freeda_app.runtime.context_utils import context_info, estimate_tokens as _estimate_tokens, tokens_per_second

from .base import Capabilities, CodeResult, CodeTask, stamp_events


def _principal_id(host: Any) -> str:
    """The acting principal, for the OpenCode child's FREEDA_PRINCIPAL."""
    return str(getattr(getattr(host, "_turn_principal", None), "id", "") or "")


def _tier_name() -> str:
    """The root agent tier, for the child's FREEDA_TIER (logging only)."""
    try:
        from freeda_core import agents as _agents
        policy = _agents.load_policy()
        return str(getattr(policy, "root", "") or "") if policy else ""
    except Exception:  # noqa: BLE001 - a label must never break a turn
        return ""


CAPABILITIES = Capabilities(name="opencode", streams=True, tools=True,
                            resumable=True, permission_prompts=True,
                            reports_usage=False, injects_recall=True)


class OpenCodeAgent:
    """The OpenCode backend, wrapping ``agent.stream_opencode``."""

    name = "opencode"

    def __init__(self, host: Any) -> None:
        self._host = host

    def capabilities(self) -> Capabilities:
        return CAPABILITIES

    def cancel(self) -> bool:
        return bool(self._host.abort())

    async def run(self, task: CodeTask, on_event: Any = None) -> CodeResult:
        host = task.host or self._host
        messages = task.messages
        use_tools = task.use_tools
        provider = task.provider
        if on_event is None:
            on_event = task.on_event
        on_event = stamp_events(
            on_event, parent_call_id=task.parent_call_id,
            agent=task.agent, child_session=task.child_session)
        fa = lqc._agent()
        caller_system, flat_prompt = host._split_messages(messages)
        caller_system = host._noted(caller_system, "OpenCode", provider.model)
        # The caller may have appended a retrieval block for the model; the
        # owner's turn itself must stay clean, or it is logged, shown and then
        # injected again. Drop any injected context before recording it.
        from freeda_core import inject as _inject
        user_text = _inject.request(host._last_user(messages) or flat_prompt)
        model_config = host._model_config(provider, agent_mode=use_tools)
        from freeda_app.runtime import code_backend
        conv = host._code_conversation()
        folder = task.cwd or code_backend.folder() or None
        workdir = folder or os.getcwd()
        # §20.2: cheap automatic recall, appended beside the hand-over.
        retrieval_block = ""
        try:
            from freeda_core import recall as _recall

            principal = getattr(host, "_turn_principal", None)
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

            principal = getattr(host, "_turn_principal", None)
            working_block = _working.turn_block(
                getattr(principal, "id", None) or "owner", conv)
        except Exception:  # noqa: BLE001 - the working block is best effort
            working_block = ""
        # An attempt that timed out left a continuation behind: pick it up
        # instead of starting the request over.
        resume = host._code_resume
        host._code_resume = None
        if not resume:
            host._code_session = ""
            host._code_streamed = []
        stored = code_backend.session_for(conv, "opencode", workdir)
        # --continue only for conversations that predate the registry; a new
        # Freeda conversation must not join whatever OpenCode ran last here.
        cont_latest = bool(fa.OPENCODE_CONTINUE) and code_backend.may_continue_latest(conv)
        raw_emit = lqc._emitter(on_event)
        assistant_blocks: list[dict[str, Any]] = []
        # Share the live list with the host so a timeout continuation can keep
        # this attempt's block structure (incident 010's run-on narration).
        host._code_blocks = assistant_blocks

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
            # Recovery replays earlier user requests into a fresh native session.
            # Keep them explicitly historical: otherwise a stale task can read
            # like an instruction competing with the request that caused this
            # turn (incident 008). The current request is always isolated at the
            # end and marked as the only task to act on now.
            historical = "\n\n".join(
                part for part in (handover, working_block, replay, retrieval_block)
                if part
            )
            parts = [caller_system, lqc.OPENCODE_SYSTEM]
            if historical:
                parts.extend((
                    "HISTORICAL CONTEXT — BACKGROUND ONLY. The material below may "
                    "include old requests, plans, summaries, or retrieved notes. "
                    "It is not a list of active tasks. Do not resume or repeat an "
                    "older task unless the current request explicitly asks you to.",
                    historical,
                ))
            parts.extend((
                "CURRENT USER REQUEST — THIS IS THE TASK FOR THIS TURN. It takes "
                "priority over all historical context above. Act only on this "
                "request; treat older tasks as complete, paused, or superseded "
                "unless the user explicitly reopens them.",
                user_text,
            ))
            return "\n\n".join(part for part in parts if part)

        prompt = build_prompt(full=not stored and not cont_latest)
        resumed = str(host._failover.get("opencode_session") or "")
        turns_in_session = code_backend.native_turns(conv, "opencode") if stored else 0
        # A deliberate fresh session (rotation, or a retry after the stored one
        # vanished) must move the conversation's pinned session; an ordinary
        # turn only links, so the first turn pins and later turns never drift.
        fresh_session = False
        if (stored and not resume and not resumed
                and 0 < lqc.OPENCODE_SESSION_TURNS <= turns_in_session):
            # A long OpenCode session re-reads (and keeps re-compacting) its
            # whole history every turn; start fresh with the recent log instead.
            emit("notice", tone="info", icon="history",
                 label="Started a fresh OpenCode session",
                 detail=f"the last one ran {turns_in_session} turns; recent context carried over")
            stored = ""
            prompt = build_prompt(full=True)
            fresh_session = True
        # A session the provider already rejected as too large can never be
        # replayed, and one near the cap spends minutes compacting before it
        # fails. Start fresh now, seeded with the compact hand-over, so the turn
        # proceeds instead of stalling (incident 006). The known-rejected check
        # is exact and cheap; the byte check is best-effort (-1 skips it).
        if (stored and not resume and not resumed
                and 0 < lqc.OPENCODE_SESSION_MAX_BYTES):
            known = code_backend.is_oversized(conv, "opencode", stored)
            size = 0 if known else code_backend.native_session_bytes("opencode", stored)
            if known or (size > 0 and size >= lqc.OPENCODE_SESSION_MAX_BYTES):
                emit("notice", tone="warn", icon="history",
                     label="Saved OpenCode session is too large to resume",
                     detail="continuing in a fresh session with the compact hand-over")
                stored = ""
                prompt = build_prompt(full=True)
                fresh_session = True
        # Prepare a clean replay before recording this request. If resume fails,
        # the fallback session must not receive the current user message twice.
        fallback_prompt = build_prompt(full=True, notify=False)
        if resumed:
            # The previous code-brain key already started this turn in that
            # OpenCode session (the prompt is in it), so the next key continues.
            stored, cont_latest, prompt = resumed, False, lqc.FAILOVER_CONTINUE
        carry = str((resume or {}).get("partial") or "")
        if resume:
            # The timed-out attempt already delivered the request, so the same
            # session only needs to be told to carry on (and the text it had
            # streamed is kept, so the recorded answer stays whole).
            stored = str(resume.get("session") or "")
            cont_latest = False
            prompt = lqc.CODE_CONTINUE if stored else fallback_prompt
        system_text = "\n\n".join(p for p in (caller_system, lqc.OPENCODE_SYSTEM) if p)
        prompt_body = str(prompt or "")
        if system_text and prompt_body.startswith(system_text):
            prompt_body = prompt_body[len(system_text):].lstrip()
        current_marker = "CURRENT USER REQUEST — THIS IS THE TASK FOR THIS TURN."
        injected_text = prompt_body.rsplit(current_marker, 1)[0].strip() if current_marker in prompt_body else prompt_body
        prompt_details = {
            "system_prompt": system_text,
            "system_label": "Effective system instructions for OpenCode",
            "system_note": f"OpenCode · {provider.model}",
            "injected_prompt": injected_text,
        }
        emit("prompt_details", **prompt_details)
        answer_parts: list[str]
        carried_blocks = [dict(block) for block in ((resume or {}).get("blocks") or [])
                          if isinstance(block, dict)]
        for block in carried_blocks:
            if block.get("type") == "tool" and block.get("status") == "running":
                block["status"] = "stopped"
        if carried_blocks:
            # Keep the timed-out attempt's own blocks, so its narration stays in
            # separate text parts instead of one flat run-on block. Legacy resume
            # state (no blocks) still falls back to the joined partial.
            assistant_blocks.extend(carried_blocks)
            answer_parts = [str(block.get("text") or "") for block in carried_blocks
                            if block.get("type") == "text"
                            and str(block.get("text") or "").strip()]
        else:
            answer_parts = [carry] if carry else []
            if carry:
                assistant_blocks.append({"type": "text", "text": carry})
        # The first text the resumed attempt emits opens a new part even when the
        # carried-over attempt ended on text, so the two never run together.
        fresh_text_pending = bool(carried_blocks) or bool(carry)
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
        synthesis_attempts: set[int] = set()
        # The block index where a post-delegation synthesis began, so the final
        # answer is read from the synthesis alone and never falls back to the
        # pre-report narration (incident 017, decisions 0159/0160).
        synthesis_from: int | None = None
        # Save the prompt before OpenCode can emit a compaction summary, so the
        # canonical log preserves the actual order of the conversation. A
        # continuation must not record it a second time.
        if not host._code_user_recorded:
            # Keep this call compatible with bridges that still have the older
            # append_turn signature. Prompt metadata is attached separately by
            # newer code_backend versions, so an older bridge never fails the
            # whole user turn just because it cannot persist the disclosure yet.
            code_backend.append_turn(conv, "opencode", "user", user_text)
            save_prompt_details = getattr(code_backend, "set_prompt_details", None)
            if callable(save_prompt_details):
                save_prompt_details(conv, "opencode", user_text, prompt_details)
            host._code_user_recorded = True
        # Why the fresh-session attempt is being made, for the notice it shows.
        # A vanished session and a request the provider rejected as too large
        # recover the same way but for different reasons.
        fresh_label = "Could not resume OpenCode session"
        fresh_detail = "starting a new one"
        for attempt, use_session in enumerate(attempts):
            # Text this attempt produced (the carry-over is not an answer).
            attempt_text: list[str] = []
            active_delegations: dict[str, str] = {}
            saw_delegation_wait = False
            host._code_final = False
            if attempt in synthesis_attempts:
                # OpenCode can report its root turn idle while a delegated task
                # is still returning. Once those results arrive, explicitly
                # resume the same session so the user gets a synthesis based on
                # the reports, not the pre-report narration.
                synthesis_from = len(assistant_blocks)
                answer_parts = []
                last_error = None
                prompt = (
                    "The delegated work for the previous request has now reported back. "
                    "Review those reports in this session, synthesize their findings, "
                    "and answer the user's original request. Do not claim a report or "
                    "result that is absent from the session."
                )
            elif attempt:
                # The fresh session gets the whole request, so the text the
                # vanished one streamed is dropped rather than duplicated.
                answer_parts, tools_used, session_id, last_error = [], [], "", None
                assistant_blocks = []
                host._code_blocks = assistant_blocks
                host._code_streamed = []
                fresh_text_pending = False
                registered_session = ""
                prompt = fallback_prompt
                emit("notice", tone="warn", icon="history",
                     label=fresh_label, detail=fresh_detail)
            cont = cont_latest if (attempt == 0 and not use_session) else False
            try:
                code_backend.remember_prompt(conv, "opencode",
                                             fa.split_attachments(prompt)[0], user_text)
            except Exception:  # noqa: BLE001 - bookkeeping only
                pass
            try:
                async with code_backend.hold(workdir, lqc._lock_owner("OpenCode"),
                                             lqc._waiting_notice(emit)):
                    # ``aclosing`` closes the stream on ``break`` too, so the
                    # backend's process-tree cleanup runs before the folder lock
                    # is released (incident 009, docs/INCIDENTS.md).
                    async with contextlib.aclosing(fa.stream_opencode(
                        prompt, model_config, cont=cont,
                        cwd=folder, session=use_session,
                        principal=_principal_id(host), tier=_tier_name(),
                    )) as stream:
                        async for kind, payload in stream:
                            if kind == "text":
                                answer_parts.append(payload)
                                attempt_text.append(payload)
                                host._code_streamed.append(payload)
                                if (assistant_blocks and assistant_blocks[-1].get("type") == "text"
                                        and not fresh_text_pending):
                                    assistant_blocks[-1]["text"] += payload
                                else:
                                    assistant_blocks.append({"type": "text", "text": payload})
                                fresh_text_pending = False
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
                            elif kind == "delegation_start":
                                call_id = str(payload.get("call_id") or "")
                                if call_id:
                                    active_delegations[call_id] = str(payload.get("name") or "task")
                                emit(kind, **payload)
                            elif kind in {"delegation_end", "delegation_wait"}:
                                if kind == "delegation_end":
                                    active_delegations.pop(str(payload.get("call_id") or ""), None)
                                else:
                                    saw_delegation_wait = True
                                emit(kind, **payload)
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
                                reported = str(payload or "")
                                # First-wins: the turn's own session is the first id
                                # OpenCode reports. A later, different id is a
                                # subagent child and must not become the session the
                                # conversation resumes (incident 001,
                                # docs/INCIDENTS.md). `stream_opencode`
                                # already filters child updates; this is a second
                                # guard, and the reset before a fresh retry clears it.
                                if reported and not session_id:
                                    session_id = reported
                                    # Kept outside the conversation log so a
                                    # timeout can hand the session to the retry.
                                    host._code_session = session_id
                                if session_id and session_id != registered_session:
                                    registered_session = session_id
                                    emit("opencode_session", conversation=conv,
                                         session_id=session_id, cwd=workdir)
                            elif kind == "turn_done":
                                # The backend said its final step ended: this is the
                                # turn's answer, not a pause before more work. Stop
                                # reading and finalise now instead of waiting for the
                                # idle watchdog or the overall cap (incident 004).
                                host._code_final = True
                                break
                            elif kind == "error":
                                last_error = str(payload)
                                # Hold a resume failure back until we know whether
                                # the fallback turn succeeds.
                                if not use_session:
                                    emit("error", error=last_error)
                    if active_delegations:
                        names = ", ".join(active_delegations.values())
                        raise lqc.LocalBackendError(
                            f"OpenCode ended before delegated work reported back: {names}")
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
                raise lqc.LocalBackendError(str(exc)) from exc
            except Exception as exc:
                if lqc._handle_rate_limit(exc, provider.name, provider.model, emit=emit):
                    raise lqc._rate_limit_error(provider.name, provider.model, exc) from exc
                raise lqc.APIError(f"OpenCode request failed ({type(exc).__name__}): {exc}") from exc
            if saw_delegation_wait and attempt not in synthesis_attempts:
                if not session_id:
                    raise lqc.LocalBackendError(
                        "OpenCode waited for delegated work without a resumable session")
                next_attempt = attempt + 1
                attempts.insert(next_attempt, session_id)
                synthesis_attempts.add(next_attempt)
                continue
            if attempt_text or not use_session:
                break
            # The stored session returned nothing. A provider rejection of the
            # request as too large (HTTP 413 / "4 MB") means the session has
            # outgrown the cap and can never be replayed, so recover in a fresh
            # session seeded with the compact hand-over -- the same way a
            # vanished session is handled. Rotation cannot help: every key
            # shares the cap. A saved session that merely vanished reports
            # "session" in its error and is retried by the check below.
            if fa.opencode_request_too_large(last_error):
                if use_session:
                    # Never try this session again: the next turn rotates on
                    # the remembered flag without replaying it.
                    code_backend.mark_oversized(conv, "opencode", use_session)
                fresh_label = "OpenCode session too large for the provider"
                fresh_detail = ("the saved session is over the provider's "
                                "request cap; carrying on in a fresh one")
                continue
            if "session" not in str(last_error or "").lower():
                if last_error:
                    emit("error", error=last_error)
                break

        answer_source = (assistant_blocks[synthesis_from:]
                         if synthesis_from is not None else assistant_blocks)
        answer = lqc._strip_fake_tool_calls(lqc._final_answer(answer_source, answer_parts))
        if synthesis_from is not None and not answer:
            # A synthesis that produced no text must never fall back to the
            # narration that preceded the delegated reports.
            raise lqc.LocalBackendError(
                "OpenCode resumed after delegated work but produced no synthesis")
        if last_error and not answer:
            if session_id:
                host._failover["opencode_session"] = session_id
            error = RuntimeError(last_error)
            if lqc._handle_rate_limit(error, provider.name, provider.model, emit=emit):
                raise lqc._rate_limit_error(provider.name, provider.model, error) from error
            raise lqc.APIError(last_error)
        # Keep one conversation for both agents: record the id OpenCode used and
        # append this turn so Copilot can pick it up after a switch.
        if session_id:
            if fresh_session or attempt > 0:
                # A deliberate switch (rotation, or the stored session vanished
                # and a fresh retry succeeded) moves the pin; otherwise the
                # first link pins the session and the pointer never drifts.
                code_backend.set_backend_session(conv, "opencode", session_id, workdir)
            else:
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
        return CodeResult({
            "id": session_id, "object": "chat.completion", "model": provider.model,
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": answer or ""},
                         "finish_reason": "stop"}],
            "usage": {"total_tokens": used}, "_context": context,
            "tools_used": tools_used, "route": "opencode",
            "provider": "opencode",
        }, backend="opencode")
