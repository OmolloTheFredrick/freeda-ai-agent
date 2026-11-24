"""Phase C1: the code-mode backends behind one small interface.

Code mode today has three backends -- OpenCode, Codex and Copilot -- each with
its own turn orchestration inline in :mod:`local_qwen_client`. This package
gives them a name and one shape (:class:`CodingAgent`) so a later phase can run
them as sub-agents without another copy of the plumbing.

Nothing here changes behaviour: the adapters are the *same* turn code, moved out
of ``local_qwen_client`` and wrapped around the existing primitives
(``agent.stream_opencode``, ``codex_agent.CodexCodeAgent``,
``copilot_agent.CopilotCodeAgent``). The host (``LocalLMClient``) still owns the
per-turn state -- the resume carry-over, the fail-over session, the streamed
text -- and is handed to every adapter as ``task.host``.

Standard library only.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Callable, Optional, Protocol, runtime_checkable

#: Event kinds every backend normalizes to (``on_event(kind, payload)``). Not
#: enforced, but the contract the workspace and the mobile bridge already read.
EVENT_KINDS: tuple[str, ...] = (
    "text", "reasoning", "tool_start", "tool_end", "notice", "session",
    "model", "error", "opencode_session",
)


@dataclass(frozen=True)
class Capabilities:
    """What a coding backend can do, as one plain record.

    ``streams``     emits incremental text/reasoning deltas.
    ``tools``       runs tools and reports ``tool_start``/``tool_end``.
    ``resumable``   can continue an interrupted turn in the same session.
    ``permission_prompts``  asks the owner before a sensitive action.
    ``reports_usage``       the provider returns a real usage/context block.
    ``injects_recall``      appends automatic recall to the turn (OpenCode only).
    """

    name: str
    streams: bool = True
    tools: bool = True
    resumable: bool = True
    permission_prompts: bool = False
    reports_usage: bool = False
    injects_recall: bool = False

    def as_dict(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "streams": self.streams,
            "tools": self.tools,
            "resumable": self.resumable,
            "permission_prompts": self.permission_prompts,
            "reports_usage": self.reports_usage,
            "injects_recall": self.injects_recall,
        }


@dataclass
class CodeTask:
    """One code-mode turn, in the neutral shape every adapter accepts.

    ``host`` is the ``LocalLMClient`` that owns the turn state and the shared
    helpers (``_split_messages``, ``_model_config``, the resume carry-over).
    ``parent_call_id``/``agent``/``child_session`` are C1's reserved slots for
    sub-agent provenance; they are stamped onto every event and nothing reads
    them yet.
    """

    messages: list[dict[str, Any]]
    on_event: Optional[Callable[[str, dict[str, Any]], None]] = None
    use_tools: bool = True
    provider: Any = None
    host: Any = None
    parent_call_id: Optional[str] = None
    agent: Optional[str] = None
    child_session: Optional[str] = None


@dataclass
class CodeResult:
    """The result dict a backend returns, plus where it came from.

    ``result`` is the exact dict the inline path returned (``id``,
    ``object``, ``model``, ``choices``, ``usage``, ``_context``, ``tools_used``,
    ``route``, ``provider``), so ``.payload`` is byte-identical to the old
    return value. The dict-style pass-through keeps any older caller working.
    """

    result: dict[str, Any]
    backend: str = ""
    events: list[tuple[str, dict[str, Any]]] = field(default_factory=list)

    @property
    def payload(self) -> dict[str, Any]:
        return self.result

    def __getitem__(self, key: str) -> Any:
        return self.result[key]

    def __contains__(self, key: object) -> bool:
        return key in self.result

    def get(self, key: str, default: Any = None) -> Any:
        return self.result.get(key, default)

    def keys(self) -> Any:
        return self.result.keys()


def stamp_events(on_event: Optional[Callable[[str, dict[str, Any]], None]],
                 *, parent_call_id: Optional[str] = None,
                 agent: Optional[str] = None,
                 child_session: Optional[str] = None,
                 ) -> Optional[Callable[[str, dict[str, Any]], None]]:
    """Wrap ``on_event`` so every payload carries C1's provenance slots.

    The keys are always present and default to ``None`` (Phase C1); nothing
    consumes them yet, so this is additive and every existing reader keeps
    working (they use ``payload.get(...)``).
    """
    if on_event is None:
        return None

    def emit(kind: str, payload: dict[str, Any]) -> None:
        tagged = dict(payload) if payload else {}
        tagged["parent_call_id"] = parent_call_id
        tagged["agent"] = agent
        tagged["child_session"] = child_session
        on_event(kind, tagged)

    return emit


@runtime_checkable
class CodingAgent(Protocol):
    """One code-mode backend, behind a single shape (Phase C1)."""

    name: str

    def capabilities(self) -> Capabilities: ...

    async def run(self, task: CodeTask,
                  on_event: Optional[Callable[[str, dict[str, Any]], None]] = None,
                  ) -> CodeResult: ...

    def cancel(self) -> bool: ...
