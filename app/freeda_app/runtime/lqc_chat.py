"""The chat-turn runners and guards. Extracted methods of ``LocalLMClient``."""
from __future__ import annotations

import asyncio
import concurrent.futures
import json
import os
import re
import threading
import time
import traceback
import urllib.error
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.runtime.local_qwen_client") or sys.modules.get("local_qwen_client")
    if mod is not None:
        return mod
    return __import__("freeda_app.runtime.local_qwen_client", fromlist=["x"])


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
    mod = _facade()._load_brains()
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
    # ``chain`` may select the designated paid DeepSeek candidate after a
    # usage refresh crosses its 99% threshold. Re-resolve before ordering so
    # this turn follows the refreshed reading instead of waiting for the
    # next turn.
    try:
        refreshed_candidates = mod.chain(brain)
        if refreshed_candidates:
            candidates = refreshed_candidates
    except Exception:  # noqa: BLE001 - routing refresh never breaks a turn
        pass

    emit = _facade()._emitter(on_event)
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
    usable = [c for c in ordered if not _facade()._known_dry(mod, c)]
    if ordered and not usable:
        try:
            message = mod.exhausted_message(brain)
        except Exception:  # noqa: BLE001 - a hint never blocks the report
            message = f"Every {brain} key is out of quota or cooling down"
        raise _facade().APIError(message)
    if usable:
        ordered = usable

    # Cost cap (opt-in): if the tier's cheapest priced candidate would spend
    # more than the configured per-turn budget, ask first. Inert with no
    # budget or no prices; code/OpenCode turns cost from their own ledger,
    # so they are left alone.
    if not ephemeral and plan.provider != "opencode":
        mod_cost = _facade()._load_cost()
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
                raise _facade().APIError(decision.get("message")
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
                is_deepseek_route = (
                    cand.provider == "tokenharbor" and cand.model in {
                        "deepseek-v4.1-flash:free",
                        "deepseek-v4.1-flash-1017",
                    }
                )
                last_exc = (_facade().APIError(
                    "TokenHarbor DeepSeek route failed; check model access "
                    "and account balance."
                ) if is_deepseek_route else exc)
                if category == "local_backend":
                    # OpenCode failed before the request reached a model.
                    # Do not cool down this candidate or churn through the
                    # provider chain for an error keys cannot repair.
                    detail = ("details redacted" if is_deepseek_route
                              else str(exc)[:200])
                    self._log(f"[freeda] local OpenCode failure; skipping "
                              f"provider rotation: {detail}")
                    if is_deepseek_route:
                        raise last_exc
                    raise
                failure_reported = False
                free_quota_check = getattr(
                    mod, "tokenharbor_deepseek_free_quota_error", None)
                try:
                    is_deepseek_free_quota = (
                        category == "rate_limit" and
                        callable(free_quota_check) and
                        free_quota_check(cand, exc)
                    )
                except Exception:  # noqa: BLE001 - classification is best effort
                    is_deepseek_free_quota = False
                if is_deepseek_free_quota:
                    try:
                        mod.report_failure(brain, cand, category, str(exc))
                        failure_reported = True
                    except Exception:  # noqa: BLE001
                        pass
                    try:
                        nxt = mod.next_available(brain, exclude=tried)
                    except Exception:  # noqa: BLE001
                        nxt = None
                    if (nxt is not None and
                            nxt.provider == "tokenharbor" and
                            nxt.model in {
                                "deepseek-v4.1-flash:free",
                                "deepseek-v4.1-flash-1017",
                            }):
                        pending = [nxt] + [c for c in pending
                                           if c.id != nxt.id]
                        self._log(
                            "[freeda] DeepSeek free allowance key is exhausted; "
                            "using the next available DeepSeek route."
                        )
                        continue
                if category == "rate_limit" and _facade()._account_free_cap(mod, exc):
                    # The provider named an account-level free cap: every key
                    # in this provider's pool shares the allowance, so
                    # rotating to the next key cannot help. Cool this
                    # candidate, drop the rest of the provider from the turn,
                    # and fall through to a different provider when one is
                    # left instead of burning a timeout per key.
                    if not failure_reported:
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
                        if is_deepseek_route:
                            raise last_exc
                        raise
                    continue
                if category == "timeout" and plan.name == "code" \
                        and not _facade()._is_idle_stall(exc):
                    # A slow code turn is the request (or the backend), not
                    # the key. Leave this candidate's health alone and raise:
                    # the timeout guard in chat()/achat() resumes the same
                    # session, so the turn continues without switching keys.
                    detail = ("request timed out; keeping the selected "
                              "candidate and resuming" if is_deepseek_route
                              else f"{str(exc)[:160]}")
                    self._log(f"[freeda] code turn timed out; keeping "
                              f"{cand.label}: {detail}")
                    if is_deepseek_route:
                        raise last_exc
                    raise
                if category == "timeout" and plan.name == "code":
                    # The idle watchdog: OpenCode went quiet before its first
                    # tool, so this key never answered. Cool it and walk on
                    # instead of resuming into the same silence.
                    detail = ("details redacted" if is_deepseek_route
                              else str(exc)[:160])
                    self._log(f"[freeda] {cand.label} went silent before any "
                              f"output; rotating: {detail}")
                if not failure_reported:
                    try:
                        mod.report_failure(brain, cand, category, str(exc))
                    except Exception:  # noqa: BLE001
                        pass
                if not mod.should_rotate(category):
                    if is_deepseek_route:
                        raise last_exc
                    raise
                # An idle stall is cheap (OPENCODE_IDLE_TIMEOUT, not the
                # full cap) and means the key never answered, so walk the
                # whole pool: each stall cools its key, and a genuinely dry
                # one is skipped outright next turn. A full timeout is
                # expensive, so give it one other key and then treat it as
                # the request itself.
                if category == "timeout" and not _facade()._is_idle_stall(exc):
                    timeouts += 1
                    if timeouts > 1:
                        if is_deepseek_route:
                            raise last_exc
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
                detail = ("details redacted" if is_deepseek_route
                          else str(exc)[:160])
                self._log(f"[freeda] {cand.label} failed ({category}): "
                          f"{detail}")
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
    raise _facade().APIError(f"no usable candidate left for the {brain} brain")


async def _run_chat_once(self, messages: list[dict[str, Any]], max_tokens: Optional[int],
                         modes: set[str], on_event,
                         ephemeral: bool = False,
                         use_tools: Optional[bool] = None,
                         tier: Optional[str] = None) -> dict[str, Any]:
    emit = _facade()._emitter(on_event)
    plan = self._resolve(modes, use_tools, text=self._last_user(messages),
                         tier=tier)
    if not ephemeral:
        # Ephemeral one-shots (widget summaries) must not race a live turn's
        # mode, which decides the tool subset for that turn.
        self._active_modes = set(modes)

    if plan.provider == "opencode":
        emit("route", label=_facade()._code_label(plan.label), route=plan.name)
        return await self._run_code(messages, plan.tools, on_event, self._opencode_provider())

    prov = self._active_provider()
    if self._is_opencode(prov):
        emit("route", label=_facade()._code_label(plan.label), route=plan.name)
        return await self._run_code(messages, plan.tools, on_event, prov)

    emit("route", label=plan.label, route=plan.name)
    return await self._run_pyclaw(messages, max_tokens, plan, on_event,
                                  ephemeral=ephemeral)


async def _guarded(self, messages, max_tokens, modes, on_event,
                   ephemeral: bool = False,
                   use_tools: Optional[bool] = None,
                   tier: Optional[str] = None) -> dict[str, Any]:
    # The agent runs on this loop thread; set the principal inside the
    # coroutine so tools and the policy gate can read _facade().access.current().
    with _facade().access.use(getattr(self, "_turn_principal", None) or _facade().access.OWNER_LOCAL):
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
            shared = None if isolated else await _facade()._shared_turn_lock(_facade()._emitter(on_event))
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
                _facade()._release_shared_turn_lock(shared)
    if not ephemeral and self.share_role == "follow" and not isolated:
        # Code turns key their conversation off the resumed transcript.
        try:
            self.sync_shared_chat()
        except Exception as exc:  # noqa: BLE001
            print(f"[freeda] shared chat sync failed: {exc}", flush=True)
    return await self._run_chat(messages, max_tokens, modes, on_event,
                                ephemeral=ephemeral, use_tools=use_tools,
                                tier=tier)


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
        _facade().reset_turn_taint()
    self._turn_principal = principal or _facade().access.OWNER_LOCAL
    if not ephemeral:
        self._prime_native_code_tools()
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
                _facade()._LoopThread.get().loop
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
            except _facade().APIError as exc:
                if not self._is_timeout_failure(exc):
                    raise
                failure = exc
            if (not self._abort.is_set() and self._code_final
                    and plan.name == "code"):
                # The backend already reported its final step ended, so the
                # answer is complete: close the turn with it instead of
                # continuing a finished turn (incident 004).
                return self._streamed_code_result()
            if attempt >= retries or self._abort.is_set():
                if isinstance(failure, _facade().APIError):
                    raise failure
                raise _facade().APIError(f"request timed out after {timeout:.0f}s") from failure
            self._queue_resume(plan, timeout, on_event)
        raise _facade().APIError(f"request timed out after {timeout:.0f}s")
    finally:
        # A continuation must never outlive the turn that queued it.
        self._code_resume = None
        self._code_turn_conv = ""
        self._timeout_resume = None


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
             text: str = "", tier: Optional[str] = None) -> _facade().Route:
    """Resolve active modes into a Route.

    ``tier`` names a brain/tier explicitly, bypassing the mode map and the
    per-turn router. Background chores (session summaries, news, song info)
    use it to pin themselves to ``utility`` so they never spend a chat-mode
    turn's tier, whatever the user has configured for chat.
    """
    from freeda_app.runtime import context as ctx
    is_code = "code" in modes
    has_tools = ctx.needs_tools(modes) if use_tools is None else use_tools
    persistent = ctx.needs_memory(modes)
    if is_code:
        if ctx.code_native():
            # §22 C2: run the code turn on PyClaw's own loop with the native
            # code toolset; code_task hands the heavy work to the backend.
            return _facade().Route("code", "pyclaw", True, "active",
                         ctx.code_label(), lean=False, brain="code")
        return _facade().Route("code", "pyclaw", False, "opencode",
                     ctx.code_label(), lean=False, brain="code")
    brain = tier or self._route_brain(modes, text)
    if has_tools:
        return _facade().Route("modes", "pyclaw", True, "active",
                    ctx.label_for_modes(modes), lean=False, brain=brain)
    return _facade().Route("modes", "pyclaw", False, "active",
                ctx.label_for_modes(modes), lean=False, brain=brain)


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


def _log(self, message: str) -> None:
    if self.verbose:
        print(message, flush=True)


def chat(self, messages, max_tokens=None, use_tools=None, on_event=None,
         modes=None, *, _plan_override=None, ephemeral: bool = False,
         principal=None, tier: Optional[str] = None) -> dict[str, Any]:
    if modes is None:
        modes = {"chat"}
    if not ephemeral:
        self._active_modes = set(modes)
        _facade().reset_turn_taint()
    self._turn_principal = principal or _facade().access.OWNER_LOCAL
    if not ephemeral:
        self._prime_native_code_tools()
    plan = _plan_override or self._resolve(modes, use_tools,
                                          text=self._last_user(messages),
                                          tier=tier)
    loop_thread = _facade()._LoopThread.get()
    if threading.current_thread() is loop_thread.thread:
        raise _facade().APIError("chat() was called from the agent loop itself; "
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
                raise _facade().APIError("the request was stopped") from exc
            except concurrent.futures.TimeoutError as exc:
                future.cancel()
                failure: BaseException = exc
            except _facade().APIError as exc:
                if not self._is_timeout_failure(exc):
                    raise
                failure = exc
            if (not self._abort.is_set() and self._code_final
                    and plan.name == "code"):
                # The backend already reported its final step ended, so the
                # answer is complete: close the turn with it instead of
                # continuing a finished turn (incident 004).
                return self._streamed_code_result()
            if attempt >= retries or self._abort.is_set():
                if isinstance(failure, _facade().APIError):
                    raise failure
                raise _facade().APIError(f"request timed out after {timeout:.0f}s") from failure
            self._queue_resume(plan, timeout, on_event)
        raise _facade().APIError(f"request timed out after {timeout:.0f}s")
    finally:
        # A continuation must never outlive the turn that queued it.
        self._code_resume = None
        self._code_turn_conv = ""
        self._timeout_resume = None
        if abortable and future is not None and self._inflight is future:
            self._inflight = None

