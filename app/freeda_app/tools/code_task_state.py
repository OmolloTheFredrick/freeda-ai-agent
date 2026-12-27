"""Run state for code tasks: the TaskRun record and the task host.

Extracted from ``code_task_tools`` — the per-task state bag, the client/
parent-turn wiring, the event emitter and the host shim the backends see.
The module-level client state lives here now; the facade re-exports the
accessors.
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field
import threading
import time
from typing import Any, Optional

# --------------------------------------------------------------------------- state

@dataclass
class TaskRun:
    """One ``code_task`` and everything needed to report or cancel it."""

    id: str
    brief: str
    tree: str
    backend: str
    tool_call_id: str = ""
    status: str = "starting"      # starting | running | complete | error | cancelled | timeout
    started: float = 0.0
    finished: float = 0.0
    head: str = ""
    dirty: str = ""
    result: str = ""
    error: str = ""
    session: str = ""
    tainted: bool = False
    tool_calls: int = 0
    isolation: str = "inplace"
    cancel_requested: bool = False
    adapter: Any = None
    #: C3: the narrowed grant the backend ran under, the per-task caps, the
    #: number of tools that actually started (quota fail-over needs "none ran"),
    #: and a grant-denied action or spent cap reported by the adapter.
    grant: Any = None
    max_tokens: int = 0
    max_cost: float = 0.0
    tools_ran: int = 0
    needs_approval: dict[str, Any] = field(default_factory=dict)
    limit: str = ""
    #: C4: a single approved re-run. ``approved_tools`` holds exactly what the
    #: owner approved; ``mutated`` is set once a tool that can change the tree
    #: ran (which refuses the re-run); ``rerun`` marks that one happened.
    approved_tools: tuple[str, ...] = ()
    mutated: bool = False
    rerun: bool = False
    #: C4 worktree isolation: the kept worktree path (empty when removed or not
    #: used), the branch, the captured diff, and whether one was created.
    worktree: str = ""
    worktree_branch: str = ""
    worktree_diff: str = ""
    worktree_used: bool = False
    #: C5 archive ingestion: the spawning session the run is parented to, and a
    #: compact tool-event log ingested as redacted tool turns so recall can find
    #: what the task did.
    parent: str = ""
    events: list[dict[str, Any]] = field(default_factory=list)


_LOCK = threading.Lock()
_TASKS: dict[str, TaskRun] = {}
_ACTIVE: dict[str, str] = {}       # tree realpath -> running task id
_HOST: dict[str, Any] = {"client": None}
_PARENT: dict[str, Optional[str]] = {"turn": None}


def set_client(client: Any) -> None:
    """Register the live ``LocalLMClient`` (so cancel/abort reach the turn)."""
    _HOST["client"] = client


def set_parent_turn(turn_id: Optional[str]) -> None:
    """Point sub-agent events at the live turn (``None`` to detach)."""
    _PARENT["turn"] = turn_id


def _client() -> Any:
    client = _HOST["client"]
    if client is not None:
        return client
    from freeda_app.runtime import local_qwen_client as lqc

    made = lqc.LocalLMClient()
    _HOST["client"] = made
    return made


def _emit(task: TaskRun, kind: str, payload: Any = None) -> None:
    # An adapter normally emits a dict payload, but ``session`` may carry a bare
    # id; wrap anything non-dict so a scalar can never crash an event.
    if payload is None:
        data: dict[str, Any] = {}
    elif isinstance(payload, dict):
        data = dict(payload)
    else:
        data = {"value": payload}
    data.setdefault("parent_call_id", task.tool_call_id)
    data.setdefault("agent", task.backend)
    # The session is only known once OpenCode reports it; prefer the live value.
    data["child_session"] = task.session or data.get("child_session")
    client = _HOST.get("client")
    forward = getattr(client, "_code_task_emit", None) if client is not None else None
    if callable(forward):
        try:
            forward(kind, data)
            return
        except Exception:  # noqa: BLE001 - fall through to the live turn
            pass
    turn = _PARENT.get("turn")
    if not turn:
        return
    try:
        from freeda_app.runtime import live_turn

        live_turn.event(turn, kind, data)
    except Exception:  # noqa: BLE001 - an event must never break a task
        pass


# --------------------------------------------------------------------------- host

class _TaskHost:
    """A per-task view of the live client for the coding-agent adapters.

    It delegates the shared helpers (message splitting, model config) to the
    live client but owns its own code-turn state, so running a task cannot
    clobber the orchestrator turn's session carry-over.
    """

    def __init__(self, client: Any, principal: Any, conversation: str = "") -> None:
        self._client = client
        self._turn_principal = principal
        self._code_resume: Optional[dict[str, Any]] = None
        self._code_session = ""
        self._code_streamed: list[str] = []
        self._code_user_record = ""
        self._code_user_recorded = False
        self._failover: dict[str, Any] = {}
        # A sub-agent run gets its own conversation, never the project's: an
        # adapter links the session it ran in at end of turn, and that must not
        # join the folder conversation the reader is looking at (the poisoning
        # behind decision 0029's adopt). Empty keeps the live client's.
        self._conversation: Optional[str] = str(conversation) or None

    def _code_conversation(self) -> str:
        if self._conversation is None:
            try:
                self._conversation = str(self._client._code_conversation())
            except Exception:  # noqa: BLE001
                self._conversation = "code-task"
        return self._conversation

    def _split_messages(self, messages: Any) -> Any:
        return self._client._split_messages(messages)

    def _last_user(self, messages: Any) -> Any:
        return self._client._last_user(messages)

    def _noted(self, *args: Any, **kwargs: Any) -> Any:
        return self._client._noted(*args, **kwargs)

    def _model_config(self, *args: Any, **kwargs: Any) -> Any:
        return self._client._model_config(*args, **kwargs)

    @staticmethod
    def _code_continuation(resume: dict[str, Any]) -> str:
        """The continuation prompt a resumed code turn uses (shared with the host)."""
        from freeda_app.runtime import local_qwen_client as lqc

        return lqc.LocalLMClient._code_continuation(resume)

    def _code_emit(self, emit: Any, kind: str, payload: dict[str, Any]) -> None:
        """Forward backend events while keeping this task's own text stream."""
        if kind == "text":
            text = str(payload.get("text") or "")
            if text:
                self._code_streamed.append(text)
        try:
            emit(kind, **payload)
        except TypeError:
            emit(kind, payload)

    def abort(self) -> bool:
        """Stop the OpenCode session server-side (the child is killed by cancel)."""
        try:
            from freeda_core import opencode_abort

            return opencode_abort.interrupt_session(self._code_session)
        except Exception:  # noqa: BLE001
            return False

