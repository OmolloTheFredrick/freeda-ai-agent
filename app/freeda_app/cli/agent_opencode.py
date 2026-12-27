"""OpenCode process and event plumbing for the Freeda agent CLI.

Extracted from ``agent`` — stderr/error parsing, attachment splitting, the
stream-event delta helpers and process-group shutdown.
"""
from __future__ import annotations

import asyncio
import os
import re
import signal

from freeda_app.cli.agent import ANSI_RE, ModelConfig, OPENCODE_STOP_GRACE

def strip_ansi(text: str) -> str: return ANSI_RE.sub("", text)

# Warnings OpenCode prints to stderr but then says it is continuing past. They
# are not why a run failed, so they must not be reported as the failure.
# Today that is the server/client version mismatch (a bundled desktop CLI
# serving an older server than the ``opencode`` binary on PATH).
OPENCODE_STDERR_NOISE = re.compile(
    r"^\s*Warning: Server at \S+ has version \S+; this client is \S+\.\s*"
    r"Continuing anyway\.\s*$",
    re.I)


def opencode_stderr_detail(text: str) -> str:
    """The part of an OpenCode stderr log that is not a "continuing" warning."""
    lines = [ln for ln in strip_ansi(str(text or "")).splitlines()
             if ln.strip() and not OPENCODE_STDERR_NOISE.match(ln)]
    return "\n".join(lines).strip()

# TokenHarbor's free tier rejects a single request over 4 MB (a topped-up
# account gets 100 MB). OpenCode surfaces it as an ``AI.Error`` event or a
# stderr line reading "This request is larger than 4 MB ...". Rotating the
# provider key cannot help -- every key shares the cap and the whole session is
# resent -- so the code adapter starts a fresh session instead. The markers are
# deliberately size-specific: a bare "InvalidRequest" or "Failed to drain
# Session" also fronts a rate limit, which is a rotation problem, not an
# oversize one.
OPENCODE_TOO_LARGE_MARKERS = (
    "larger than 4 mb",
    "larger than 100 mb",
    "request is too large",
    "request too large",
    "request entity too large",
    "payload too large",
)


def opencode_request_too_large(text: str) -> bool:
    """True when an OpenCode error says the request exceeded the size cap.

    Covers the provider's HTTP 413 wording ("larger than 4 MB") and the generic
    "request too large" phrasing, whether it arrived as a JSON error event or on
    stderr. "Failed to drain Session" is matched only next to a size hint, since
    the same wording reports a rate limit.
    """
    lower = strip_ansi(str(text or "")).lower()
    if not lower:
        return False
    if any(marker in lower for marker in OPENCODE_TOO_LARGE_MARKERS):
        return True
    return ("failed to drain session" in lower
            and ("4 mb" in lower or "too large" in lower
                 or "request entity" in lower))


def _is_opencode(model: ModelConfig) -> bool:
    mid = (getattr(model, "model_id", "") or "").lower()
    base = (getattr(model, "base_url", "") or "").lower().strip()
    return mid.startswith("opencode/") or base == "opencode"

_ATTACH_BLOCK_RE = re.compile(r"\s*<attachments>\n(.*?)\n?</attachments>\s*$", re.S)
_ATTACH_PATH_RE = re.compile(r'<file\b[^>]*?\bpath="([^"]*)"')

def split_attachments(prompt: str) -> tuple[str, list[str]]:
    """Pull the workspace's trailing <attachments> block out of a prompt.

    Returns the prompt without the block and the attached paths that still
    exist, so OpenCode receives them as real file parts (``--file``).
    """
    import html as _html
    match = _ATTACH_BLOCK_RE.search(prompt or "")
    if not match:
        return prompt, []
    paths = [_html.unescape(p) for p in _ATTACH_PATH_RE.findall(match.group(1))]
    paths = [p for p in dict.fromkeys(paths) if p and os.path.isfile(p)][:100]
    text = prompt[:match.start()].rstrip()
    return (text or "See the attached files."), paths

class _OpenCodeStalled(Exception):
    """No OpenCode output within OPENCODE_IDLE_TIMEOUT."""


class OpenCodeProcessError(RuntimeError):
    """The local OpenCode process exited without reporting a provider error."""


def _part_delta(seen: dict[str, str], key: str, text: str) -> str:
    """New suffix of one cumulative per-part stream.

    ``opencode run --format json`` re-sends a text/reasoning part's whole text on
    every event, while every consumer (the phone's merge, the server journal, the
    answer blocks) appends each payload -- so a cumulative payload doubles the
    text. Emit only what this part has not reported yet, and nothing for a
    re-send that adds no characters.
    """
    prev = seen.get(key, "")
    if text.startswith(prev):
        new = text[len(prev):]
    elif prev.endswith(text):
        new = ""
    else:
        new = text
    seen[key] = text
    return new


def _child_session_update(event: dict) -> bool:
    """Whether a ``run`` event belongs to a subagent's *child* session.

    ``opencode run --format json`` reports every line under the prompt's own
    session id, but a build that forwards child-session updates tags them
    ``opencode/child-session`` (the ACP marker) or carries the child's
    ``parentID``. A child's id must never be mistaken for the conversation's own
    session: resuming it drops the project's file and shell tools (incident 001,
    ``docs/INCIDENTS.md``).
    """
    meta = event.get("_meta")
    if isinstance(meta, dict) and "opencode/child-session" in meta:
        return True
    if event.get("parentID") or event.get("parent_id") or event.get("parentId"):
        return True
    part = event.get("part")
    if isinstance(part, dict):
        pmeta = part.get("_meta")
        if isinstance(pmeta, dict) and "opencode/child-session" in pmeta:
            return True
        if part.get("parentID") or part.get("parent_id") or part.get("parentId"):
            return True
    return False


#: Normalized OpenCode events that mean the run's final step is done. A step
#: that stopped only to call a tool is *not* final; its reason says so.
STEP_FINISH_KINDS = {"step_finish", "step_finished", "session.step.ended"}
STEP_DONE_KINDS = {"session.idle", "idle",
                   "session.completed", "session.execution.succeeded"}
#: Finish reasons that mean more work follows in the same run.
STEP_CONTINUE_REASONS = {"tool-calls", "tool_calls", "unknown"}


def _step_reason(part: dict, event: dict) -> str:
    """The step's finish reason, from whichever slot OpenCode used."""
    reason = part.get("reason", part.get("finish",
                  event.get("reason", event.get("finish"))))
    if isinstance(reason, dict):
        reason = (reason.get("normalized") or reason.get("category")
                  or reason.get("raw") or "")
    return str(reason or "").lower().replace("_", "-")


def _final_step(kind: str, part: dict, event: dict) -> bool:
    """True when this OpenCode event ends the turn's final step."""
    if kind in STEP_FINISH_KINDS:
        return _step_reason(part, event) not in STEP_CONTINUE_REASONS
    return kind in STEP_DONE_KINDS


def _is_delegation_tool(name: str) -> bool:
    """Recognise OpenCode's task/agent tools for the temporary wait barrier."""
    normal = str(name or "").strip().lower().replace("-", "_")
    return normal in {"task", "subagent", "sub_agent", "delegate", "spawn_agent"} or any(
        marker in normal for marker in ("subagent", "sub_agent", "delegate_task"))


def _signal_process_group(pid: int, sig: int) -> None:
    """Signal a run's process group, ignoring a group that has already exited."""
    try:
        os.killpg(int(pid), sig)
    except (ProcessLookupError, PermissionError):
        pass
    except (OSError, ValueError):
        pass


async def _stop_process_tree(proc, grace: float = OPENCODE_STOP_GRACE) -> bool:
    """Stop a run and every process it spawned; True once its group is gone.

    ``opencode`` spawns shell/tool children. Killing only the direct CLI child
    left a descendant running after the UI had closed the turn (incident 009),
    so the run is started as its own session/process-group leader (``pid`` is
    the group id) and the whole group is signalled here: SIGTERM, a bounded
    grace, then SIGKILL for anything that ignored the polite stop. Cancellation
    is caught so the kill still happens while the enclosing turn is unwinding.
    """
    pid = getattr(proc, "pid", None)
    if not pid:
        return True
    _signal_process_group(pid, signal.SIGTERM)
    try:
        await asyncio.wait_for(proc.wait(), grace)
    except BaseException:  # noqa: BLE001 - timeout or this task being cancelled
        pass
    _signal_process_group(pid, signal.SIGKILL)
    try:
        await proc.wait()
    except BaseException:  # noqa: BLE001
        pass
    return proc.returncode is not None

