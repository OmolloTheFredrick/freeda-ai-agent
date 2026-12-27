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

#: Tool names that mean a grant may change the working tree. A "write" grant
#: compiles to Codex's ``workspace-write`` sandbox; anything less is read-only
#: (spec §22 C3, requirement 2).
WRITE_TOOLS: tuple[str, ...] = (
    "code_patch", "code_write", "write", "edit", "apply_patch",
    "git_commit", "git_push",
)
#: Tool names that mean a grant may run a shell.
SHELL_TOOLS: tuple[str, ...] = ("exec", "bash", "shell", "code_shell")

#: C4: substrings that mark a backend-reported tool as one that can change the
#: working tree. A task that ran any of these is treated as *mutated*, so the
#: single approved re-run is refused (the first attempt may already have edited
#: files). Deliberately broad — a false positive only costs the re-run.
MUTATION_MARKERS: tuple[str, ...] = (
    "write", "edit", "patch", "apply", "create", "delete", "remove", "rename",
    "move", "mkdir", "touch", "shell", "exec", "bash", "command", "terminal",
    "str_replace", "multiedit", "notebook", "git",
)


def tool_mutates(name: str) -> bool:
    """Whether a backend tool name could change the working tree (C4)."""
    low = str(name or "").lower()
    return bool(low) and any(marker in low for marker in MUTATION_MARKERS)


def any_mutation(names: Any) -> bool:
    """Whether any tool in an iterable could change the working tree (C4)."""
    return any(tool_mutates(n) for n in (names or ()))

#: Copilot permission kinds (all 12) mapped to the Freeda tool name the narrowed
#: grant is asked about. Kinds with no write/shell/read/network analogue map to
#: their own name; the seven unhandled kinds are denied before this is reached.
PERMISSION_TOOL: dict[str, str] = {
    "shell": "exec",
    "write": "write",
    "read": "read",
    "url": "web_fetch",
    "mcp": "mcp",
}


def permission_tool(kind: str) -> str:
    """The Freeda tool name a Copilot permission ``kind`` should be judged as."""
    key = str(kind or "").strip().lower()
    return PERMISSION_TOOL.get(key, key)


def grant_allows(grant: Any, tool: str) -> bool:
    """Whether ``grant`` allows ``tool``; a missing grant is the owner (allow all)."""
    if grant is None:
        return True
    check = getattr(grant, "allows", None)
    if not callable(check):
        return True
    try:
        return bool(check(tool))
    except Exception:  # noqa: BLE001 - a malformed grant must fail closed
        return False


def _grant_allows_any(grant: Any, tools: tuple[str, ...]) -> bool:
    return grant is not None and any(grant_allows(grant, t) for t in tools)


def grant_can_write(grant: Any) -> bool:
    """Whether the grant permits changing the working tree."""
    return _grant_allows_any(grant, WRITE_TOOLS)


def grant_can_shell(grant: Any) -> bool:
    return _grant_allows_any(grant, SHELL_TOOLS)


def codex_sandbox(grant: Any) -> str:
    """The Codex sandbox for ``grant`` (spec §22 C3, requirement 2).

    Returns ``""`` when there is no grant, so the caller keeps the existing
    ``FREEDA_CODEX_SANDBOX`` default (flag-0 behaviour). ``danger-full-access``
    stays an explicit owner override and is never derived from a grant.
    """
    if grant is None:
        return ""
    return "workspace-write" if grant_can_write(grant) else "read-only"


def codex_approval_policy(grant: Any) -> str:
    """Codex's approval policy for ``grant`` (``""`` keeps the env default)."""
    return "" if grant is None else "on-request"


def status_extra(grant: Any, result: dict[str, Any]) -> dict[str, Any]:
    """C3 payload keys for a grant-denied action or a spent per-task cap.

    Only added when a grant was passed in or the backend reported a cap, so the
    flag-0 payload stays byte-identical to Phase C2.
    """
    extra: dict[str, Any] = {}
    if grant is not None and result.get("needs_approval"):
        extra["needs_approval"] = result["needs_approval"]
        extra["status"] = "needs_approval"
    if result.get("limit"):
        extra["limit"] = str(result["limit"])
        extra.setdefault("status", "limit")
    return extra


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
    #: C3: the narrowed Phase 8a grant the backend is run under. ``None`` keeps
    #: the pre-C3 behaviour (flag-0 path / owner compatibility mode).
    grant: Any = None
    #: C3 per-task limits (0 disables): reported-usage token cap (Codex) and
    #: reported-cost cap (Copilot).
    max_tokens: int = 0
    max_cost: float = 0.0
    #: C4: the working directory the backend runs in, when it is not the selected
    #: folder (a per-task git worktree). ``""`` keeps ``code_backend.workdir()``.
    cwd: str = ""
    #: C4: exactly the tools the owner approved for this (re-)run, after a
    #: ``needs_approval``. The adapters approve these and nothing else, so a
    #: single re-run widens the grant by one tool, never the whole grant.
    approved_tools: tuple[str, ...] = ()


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
