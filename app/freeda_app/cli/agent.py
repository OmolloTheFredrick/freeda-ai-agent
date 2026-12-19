"""Freeda agent CLI (PyClaw + LM Studio / TokenHarbor / OpenRouter / OpenCode)."""
import asyncio
import dataclasses
import importlib
import inspect
import json
import os
import pkgutil
import re
import signal
import sys
from pathlib import Path

from freeda_app.runtime import prompts
import pyclaw.agents.tools as tools_pkg
from pyclaw.agents.runner import run_agent as _run_agent
from pyclaw.agents.session import SessionManager
from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ModelConfig
from freeda_app.integrations.jira_tools import JiraSearchTool, JiraGetTool, JiraCreateTool
from freeda_app.integrations.email_tool import EmailTool
from freeda_app.tools.reach_tools import ReachTranscribeTool, ReachFormatTool, ReachDoctorTool
from freeda_app.tools.freeda_memory import MemorySearchTool, MemoryAddTool
from freeda_app.tools.memory_tier_tools import (  # M2: long-term memory store; M4: inbox
    RememberTool, RecallTool, MemoryUpdateTool, MemoryInspectTool, ForgetTool,
    MemoryInboxListTool, MemoryInboxResolveTool,
    MemorySnapshotTool, MemoryChronicleTool,
)
from freeda_app.integrations.exa_tool import ExaSearchTool, ExaFetchTool, ExaAgentTool
from freeda_app.integrations.simple_web_search_tool import SimpleWebSearchTool
from freeda_app.tools.mode_tool import SwitchModeTool
from freeda_app.integrations.media_control_tool import MediaControlTool
from freeda_app.integrations.mpesa_tool import MpesaTransactionsTool
from freeda_app.shared import recent_updates
from freeda_app.tools import app_tools
from freeda_core import career
from freeda_core import sysinfo
from freeda_app.tools.working_tools import (  # M0: per-session working memory
    WorkingAddTool, WorkingGetTool, WorkingUpdateTool, WorkingDoneTool,
    WorkingClearTool,
    ContextPinTool, ContextStatusTool,
    WorkingMemoryAddTool, WorkingMemoryGetTool, WorkingMemoryClearTool,
    begin_session,
)
from freeda_app.tools.memory_file_tools import (
    MasterGetTool, MasterSetTool, ContactsSearchTool, ContactsGetTool,
    ContactsSetTool, RelationshipGetTool, RelationshipSetTool,
    SelfGetTool, SelfSetTool, IdentityGetTool, IdentityAddTool,
)
from freeda_app.tools.session_tools import SessionSummariseTool
from freeda_app.tools.recall_tools import (
    SessionSearchTool as RecallSessionSearchTool,
    SessionRecallTool,
    SessionReadTool as RecallSessionReadTool,
    SessionListTool as RecallSessionListTool,
)
from freeda_app.tools.compaction_tools import CompactNowTool
from freeda_app.tools.skill_tools import SkillReadTool, SkillAddTool, SkillUsedTool, prompt_block
from freeda_app.tools.skill_connection_tools import SkillSuggestTool, SkillStatsTool
from freeda_app.tools.meta_tools import ListAllToolsTool, ListAllSkillsTool
from freeda_app.tools.status_tools import StatusSetTool, StatusGetTool
from freeda_app.tools.notifications_tools import NotificationsTool
from freeda_app.tools.reminders_tools import RemindersTool
from freeda_app.tools.task_planner_tools import TaskPlannerTool
from freeda_app.tools.calendar_tools import CalendarTool
from freeda_app.tools.system_tools import SystemDiagnosticsTool
from freeda_app.tools.reflection_tools import ReflectionRunTool, ReflectionGetTool
from freeda_app.tools.brief_tools import BriefGetTool
# Phase C2 (§22): native code mode's jailed project tools and code-task family.
from freeda_core.codetools import (
    CodeReadTool, CodeSearchTool, CodeDiffTool, GitStatusTool, CodePatchTool,
)
from freeda_app.tools.code_task_tools import CodeTaskTool, CodeStatusTool, CodeCancelTool

# Mode logic lives in context.py, shared with assistant.py and the orb.
from freeda_app.runtime.context import (
    MODE_TOOL_NAMES, VALID_MODES,
    current_mode, label_for_mode, set_mode, tools_for_mode,
    reload_tool_config, code_native,
)

# Import the TUI implementation
from freeda_app.cli.freeda_tui import FreedaTUI

# ---------------------------------------------------------------------------
# Configuration & Model Setup
# ---------------------------------------------------------------------------
DEFAULT_MODEL_KWARGS = dict(
    provider="openai", model_id="qwen/qwen3.5-9b", api_key="lm-studio",
    base_url="http://localhost:1234/v1", temperature=0.3,
)

def model_fields() -> list:
    fields = getattr(ModelConfig, "model_fields", None)
    if fields: return list(fields)
    if dataclasses.is_dataclass(ModelConfig): return [f.name for f in dataclasses.fields(ModelConfig)]
    try: return [p for p in inspect.signature(ModelConfig).parameters if p != "self"]
    except (TypeError, ValueError): return []

def load_pyclaw_config() -> dict:
    cfg_path = Path.home() / ".pyclaw" / "pyclaw.json"
    if not cfg_path.exists(): return dict(DEFAULT_MODEL_KWARGS)
    try:
        with open(cfg_path) as f: cfg = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[warn] Could not read {cfg_path}: {exc}. Falling back to LM Studio defaults.")
        return dict(DEFAULT_MODEL_KWARGS)

    defaults = cfg.get("agents", {}).get("defaults", {})
    provider_name = defaults.get("provider", "lmstudio")
    model_id = defaults.get("model", "qwen/qwen3.5-9b")
    providers = cfg.get("models", {}).get("providers", {})
    provider_cfg = providers.get(provider_name, {})

    if not provider_cfg:
        print(f"[warn] Provider '{provider_name}' not found in {cfg_path}. Falling back to LM Studio defaults.")
        return dict(DEFAULT_MODEL_KWARGS)

    return {"provider": "openai", "model_id": model_id, "api_key": provider_cfg.get("apiKey", "lm-studio"), "base_url": provider_cfg.get("baseUrl", ""), "temperature": 0.3}

def make_model() -> "ModelConfig":
    kwargs = load_pyclaw_config()
    fields = model_fields()
    max_tokens = os.environ.get("FREEDA_MAX_TOKENS")
    if max_tokens:
        if "max_tokens" in fields: kwargs["max_tokens"] = int(max_tokens)
        else: print(f"[warn] ModelConfig has no max_tokens field; FREEDA_MAX_TOKENS ignored")
    extra = os.environ.get("FREEDA_MODEL_EXTRA")
    if extra:
        try: kwargs.update(json.loads(extra))
        except json.JSONDecodeError as exc: print(f"[warn] FREEDA_MODEL_EXTRA is not valid JSON: {exc}")
    if fields: kwargs = {k: v for k, v in kwargs.items() if k in fields}
    try: return ModelConfig(**kwargs)
    except Exception as exc:
        print(f"[error] Could not create ModelConfig with {sorted(kwargs)}: {exc}")
        raise

# ---------------------------------------------------------------------------
# Prompting & OpenCode
# ---------------------------------------------------------------------------
def _skills_block() -> str:
    """The always-loaded skill index (ids + "use when"), never full recipes."""
    try:
        return prompt_block()
    except Exception:
        return ""


TOOLS_SYSTEM_TEMPLATE = prompts.get("assistant.tools")


def build_system_prompt(tools) -> str:
    listing = "\n".join(f"- `{t.name}`: {_facade()._describe(t)}" for t in tools)
    skills = _skills_block()
    return TOOLS_SYSTEM_TEMPLATE.format(listing=listing, skills=skills)

WEB_TOOL_HINT = prompts.get("assistant.web_hint")

def expects_tool(prompt: str, names: set) -> str:
    lower = prompt.lower()
    if "web_fetch" in names and any(k in lower for k in ("http://", "https://", "webpage", "web page")): return "web_fetch"
    return ""

OPENCODE_TIMEOUT = float(os.environ.get("FREEDA_OPENCODE_TIMEOUT", "600"))
# A turn with no OpenCode output for this long (and no tool still running) has
# stalled; it is stopped instead of waiting out the full timeout. 0 disables.
OPENCODE_IDLE_TIMEOUT = float(os.environ.get("FREEDA_OPENCODE_IDLE_TIMEOUT", "180"))
# ``opencode run --format json`` writes one JSON event per line, and a tool
# result (a whole file, a test log) can easily pass asyncio's 64 KiB default
# line limit. readline() then raises "Separator is not found, and chunk exceed
# the limit" — a local stream failure, not a provider problem. Give the pipe
# room for a large event.
OPENCODE_STREAM_LIMIT = int(
    os.environ.get("FREEDA_OPENCODE_STREAM_LIMIT", str(8 * 1024 * 1024)))
OPENCODE_CONTINUE = os.environ.get("FREEDA_OPENCODE_CONTINUE", "1") != "0"
# `opencode run` is non-interactive and answers permission prompts itself. When
# the workspace approval card is available, Freeda routes those prompts to the
# user instead (FREEDA_OPENCODE_PERMISSIONS=ask, the default; see
# opencode_permissions.py). Without a UI -- or with FREEDA_OPENCODE_PERMISSIONS=auto
# -- they are auto-approved unless FREEDA_OPENCODE_AUTO=0; an explicit "deny"
# rule in opencode.json is always enforced by OpenCode.
OPENCODE_AUTO = os.environ.get("FREEDA_OPENCODE_AUTO", "1") != "0"
OPENCODE_PERMISSIONS = os.environ.get("FREEDA_OPENCODE_PERMISSIONS", "ask").strip().lower()
# A finished or stopped turn must not leave work behind. The whole process group
# is signalled, not just the opencode CLI: a shell/tool child it spawned can
# outlive the CLI and keep editing the folder after the UI closed the turn
# (incident 009, docs/INCIDENTS.md). SIGTERM is given this long before SIGKILL.
OPENCODE_STOP_GRACE = float(os.environ.get("FREEDA_OPENCODE_STOP_GRACE", "3"))

def _permission_proxy(on_notice=None):
    """A proxy that asks the user about OpenCode permissions, or None."""
    if OPENCODE_PERMISSIONS != "ask":
        return None
    try:
        from freeda_app.runtime import approvals
        if not approvals.has_sink():
            return None
        from freeda_app.runtime import opencode_permissions
        return opencode_permissions.start_proxy(on_notice=on_notice)
    except Exception as exc:
        print(f"[opencode] permission prompts unavailable, using defaults: {exc}", file=sys.stderr, flush=True)
        return None
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

async def stream_opencode(prompt: str, model: ModelConfig, cont: bool,
                          cwd: str | None = None, session: str | None = None,
                          principal: str = "", tier: str = ""):
    """Stream OpenCode JSONL events using Freeda's normalized event names.

    ``cwd`` runs OpenCode inside another project; ``session`` continues that
    exact session instead of the most recent one (``cont``). ``principal`` and
    ``tier`` are handed to the child as ``FREEDA_PRINCIPAL``/``FREEDA_TIER`` for
    its own logging only -- enforcement lives in the adapters (spec 22.1).
    """
    prompt, files = _facade().split_attachments(prompt)
    cmd = ["opencode", "run"]
    if getattr(model, "model_id", ""):
        cmd += ["--model", model.model_id]
    cmd += ["--format", "json", "--thinking"]
    for path in files:
        cmd += ["--file", path]
    if session:
        cmd += ["--session", session]
    elif cont:
        cmd.append("--continue")
    loop = asyncio.get_running_loop()
    notices: list[dict] = []
    wake = asyncio.Event()

    def on_notice(notice: dict) -> None:
        # Called from the proxy's threads while the user is being asked.
        def push() -> None:
            notices.append(notice)
            wake.set()
        loop.call_soon_threadsafe(push)

    proxy = await asyncio.to_thread(_permission_proxy, on_notice)
    # FREEDA_PRINCIPAL/FREEDA_TIER are for the child's own logs only (spec
    # 22.1); enforcement lives in the coding-agent adapters, not here.
    env = dict(os.environ)
    if principal:
        env["FREEDA_PRINCIPAL"] = str(principal)
    if tier:
        env["FREEDA_TIER"] = str(tier)
    if proxy is not None:
        # `run` replies "once" to every request; the proxy swaps in the user's answer.
        cmd += ["--server", proxy.url, "--auto"]
        env["OPENCODE_SERVER_PASSWORD"] = proxy.password
    elif OPENCODE_AUTO:
        cmd.append("--auto")
    cmd.append(prompt)
    try:
        proc = await asyncio.create_subprocess_exec(
            *cmd, stdin=asyncio.subprocess.DEVNULL, env=env, cwd=cwd or None,
            stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
            # Own session/process group so the whole tree (CLI plus any shell or
            # tool child it spawns) can be stopped as a unit (incident 009).
            start_new_session=True,
            limit=OPENCODE_STREAM_LIMIT,
        )
    except FileNotFoundError:
        if proxy is not None:
            proxy.close()
        yield ("error", "'opencode' CLI not found on PATH")
        return

    started = loop.time()

    def time_left() -> float:
        # Time spent waiting on a permission card does not count against the turn.
        paused = proxy.paused_seconds() if proxy is not None else 0.0
        return started + OPENCODE_TIMEOUT + paused - loop.time()

    last_output = started
    paused_at_output = 0.0

    def stalled() -> bool:
        # Long tool runs (builds, tests) legitimately go quiet, as do permission waits.
        if OPENCODE_IDLE_TIMEOUT <= 0 or started_tools:
            return False
        paused = proxy.paused_seconds() if proxy is not None else 0.0
        return loop.time() - last_output - (paused - paused_at_output) > OPENCODE_IDLE_TIMEOUT
    stderr_task = asyncio.ensure_future(proc.stderr.read())
    started_tools: set[str] = set()
    finished_tools: set[str] = set()
    active_delegations: dict[str, str] = {}
    tool_index = 0
    # The last error OpenCode reported as a JSON event. A nonzero exit often
    # carries only a "continuing" warning on stderr; this is the real reason.
    provider_error = ""
    # Whole text already reported per text/reasoning part, so a cumulative
    # re-send is reduced to its new suffix (see ``_facade()._part_delta``).
    text_seen: dict[str, str] = {}
    reason_seen: dict[str, str] = {}
    # The prompt's own session id, taken from the first session the run reports.
    # A later, different id is a subagent child and is ignored, so the
    # conversation's pointer can never land on a read-only run.
    root_session_id = ""
    # The final step is the turn's answer, not a pause before more work. Once
    # the backend reports the step ended, stop reading and close the turn
    # instead of waiting for the idle watchdog or the overall cap: a lingering
    # tool child can hold stdout open long after OpenCode has finished, so the
    # process exit is not a reliable end-of-turn signal (incident 004,
    # docs/INCIDENTS.md).
    finished = False
    root_final_seen = False

    async def handle_line(raw: bytes):
        nonlocal tool_index, provider_error, root_session_id, finished, root_final_seen
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            return
        try:
            event = json.loads(line)
        except (TypeError, ValueError):
            # Older OpenCode builds may ignore --format and print plain text.
            yield ("text", _facade().strip_ansi(line) + "\n")
            return
        if not isinstance(event, dict):
            return

        kind = str(event.get("type", "")).lower().replace("-", "_")
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        session_id = event.get("sessionID") or event.get("session_id")
        if session_id and not _facade()._child_session_update(event):
            # First-wins: the run's own session is the first id it reports; any
            # later id belongs to a subagent child (see ``_facade()._child_session_update``).
            if not root_session_id:
                root_session_id = str(session_id)
                yield ("session", root_session_id)

        if kind in {"text", "text_delta", "message_delta", "content_delta"}:
            part_text = part.get("text")
            if isinstance(part_text, str):
                key = str(part.get("id") or event.get("partID") or "text")
                text = _facade()._part_delta(text_seen, key, part_text)
            else:
                # A true delta (no per-part cumulative text): pass it through.
                raw_text = event.get("text", event.get("delta", ""))
                text = raw_text if isinstance(raw_text, str) else ""
            if text:
                yield ("text", text)
        elif kind in {"reasoning", "reasoning_delta"}:
            part_text = part.get("text")
            if isinstance(part_text, str):
                key = str(part.get("id") or event.get("partID") or "reasoning")
                text = _facade()._part_delta(reason_seen, key, part_text)
            else:
                raw_text = event.get("text", event.get("delta", ""))
                text = raw_text if isinstance(raw_text, str) else ""
            if text:
                yield ("reasoning", {"text": text})
        elif kind in {"tool_use", "tool", "tool_call"} or part.get("type") == "tool":
            name = str(part.get("tool") or event.get("tool") or
                       part.get("name") or event.get("name") or "tool")
            call_id = str(part.get("callID") or event.get("callID") or
                          part.get("call_id") or event.get("call_id") or
                          part.get("id") or "")
            if not call_id:
                tool_index += 1
                call_id = f"{name}:{tool_index}"
            status = str(state.get("status") or part.get("status") or
                         event.get("status") or "").lower()
            args = state.get("input", part.get("input", event.get("input")))
            if call_id not in started_tools and call_id not in finished_tools:
                started_tools.add(call_id)
                if _facade()._is_delegation_tool(name):
                    active_delegations[call_id] = name
                    yield ("delegation_start", {
                        "call_id": call_id, "name": name,
                        "label": f"Started delegated work: {name}",
                    })
                yield ("tool_start", {
                    "name": name, "args": args, "call_id": call_id,
                })
            if (status in {"completed", "complete", "success", "error", "failed"}
                    and call_id not in finished_tools):
                output = state.get("output", part.get("output", event.get("output")))
                is_error = status in {"error", "failed"} or bool(state.get("error"))
                yield ("tool_end", {
                    "name": name, "result": state.get("error") or output,
                    "error": is_error, "call_id": call_id,
                })
                started_tools.discard(call_id)
                finished_tools.add(call_id)
                if call_id in active_delegations:
                    delegation_name = active_delegations.pop(call_id)
                    yield ("delegation_end", {
                        "call_id": call_id, "name": delegation_name,
                        "error": is_error,
                        "label": f"Delegated work {'failed' if is_error else 'reported'}: {delegation_name}",
                    })
                    if root_final_seen and not active_delegations:
                        finished = True
                        yield ("turn_done", {})
        elif kind == "error":
            error = event.get("error") or event.get("message") or part.get("message") or event
            if isinstance(error, dict):
                error = error.get("message") or json.dumps(error, ensure_ascii=False)
            provider_error = f"opencode error: {error}"
            yield ("error", provider_error)
        if not _facade()._child_session_update(event) and _facade()._final_step(kind, part, event):
            # OpenCode finished its final step (or the session went idle): the
            # turn's answer is complete. Stop reading now and let the caller
            # close the turn, rather than waiting out the idle watchdog or the
            # overall cap while a lingering child holds stdout open.
            if active_delegations:
                root_final_seen = True
                yield ("delegation_wait", {
                    "agents": [{"call_id": key, "name": name}
                               for key, name in active_delegations.items()],
                    "label": "Waiting for delegated reports",
                    "detail": f"{len(active_delegations)} delegated task(s) still running",
                })
            else:
                finished = True
                yield ("turn_done", {})

    try:
        while True:
            reader = asyncio.ensure_future(proc.stdout.readline())
            waker = asyncio.ensure_future(wake.wait())
            try:
                while not reader.done():
                    while notices:
                        yield ("notice", notices.pop(0))
                    wake.clear()
                    remaining = time_left()
                    if remaining <= 0:
                        raise asyncio.TimeoutError
                    if stalled():
                        raise _facade()._OpenCodeStalled
                    if waker.done():
                        waker = asyncio.ensure_future(wake.wait())
                    await asyncio.wait({reader, waker}, timeout=min(remaining, 5.0),
                                       return_when=asyncio.FIRST_COMPLETED)
            finally:
                waker.cancel()
                if not reader.done():
                    reader.cancel()
            line = reader.result()
            while notices:
                yield ("notice", notices.pop(0))
            if not line:
                if root_final_seen and active_delegations:
                    names = ", ".join(active_delegations.values())
                    yield ("error", f"OpenCode ended before delegated work reported back: {names}")
                break
            last_output = loop.time()
            paused_at_output = proxy.paused_seconds() if proxy is not None else 0.0
            async for event in handle_line(line):
                yield event
                if finished:
                    break
            if finished:
                break
        rc = proc.returncode
        if rc is None:
            if finished:
                # The backend already said the turn is done; a lingering tool
                # child can hold stdout open, so never block on the exit here.
                try:
                    rc = await asyncio.wait_for(proc.wait(), timeout=2.0)
                except Exception:  # noqa: BLE001 - the finally block kills it
                    rc = 0
            else:
                rc = await proc.wait()
        err = (await stderr_task).decode("utf-8", "replace") if not finished else ""
        if rc != 0:
            detail = _facade().opencode_stderr_detail(err)[:300]
            if detail:
                yield ("error", f"opencode failed: {detail}")
            elif not provider_error:
                raise _facade().OpenCodeProcessError(
                    f"OpenCode exited with code {rc} without stderr output. "
                    "This points to a local OpenCode or saved-session failure, "
                    "not an API-key failure."
                )
            # Otherwise stderr held only warnings OpenCode said it was
            # continuing past, and the real error was already streamed as an
            # error event; keep that, rather than the misleading warning.
    except asyncio.TimeoutError:
        yield ("error", f"opencode timed out after {OPENCODE_TIMEOUT:.0f}s")
    except _facade()._OpenCodeStalled:
        yield ("error", f"opencode timed out: no output for {OPENCODE_IDLE_TIMEOUT:.0f}s")
    finally:
        # Runs on normal end, timeout, and cancellation (Stop). Cancellation
        # must actually terminate the child, or the OpenCode run keeps working
        # in the background after the UI says it stopped.
        if not stderr_task.done():
            stderr_task.cancel()
        if proxy is not None:
            proxy.close()
        # Stop the run's whole process group, not just the CLI child: a shell or
        # tool descendant must not survive the turn (incident 009).
        await _facade()._stop_process_tree(proc)

WORKING_TOOL_NAMES = {
    "working_add", "working_get", "working_update", "working_done",
    "working_clear", "context_pin", "context_status",
    "working_memory_add", "working_memory_get", "working_memory_clear",
}


def tool_result_text(result, limit=8000):
    """Flatten a PyClaw ``tool_end`` payload into ``(text, is_error)``."""
    if not isinstance(result, dict):
        return _facade()._short("" if result is None else result, limit), False
    is_error = bool(result.get("is_error"))
    blocks = result.get("content")
    parts = []
    if isinstance(blocks, list):
        for block in blocks:
            if not isinstance(block, dict):
                parts.append(str(block))
            elif block.get("type") == "text":
                parts.append(str(block.get("text", "")))
            elif block.get("json") is not None:
                parts.append(json.dumps(block["json"], indent=2, ensure_ascii=False))
            else:
                parts.append(str(block))
    text = "\n".join(part for part in parts if part and part.strip())
    if not text:
        # plan_step-style payloads ({"step": ..., "progress": ...}) have no
        # content blocks; show the raw dict rather than nothing.
        text = json.dumps(result, indent=2, ensure_ascii=False)
    return _facade()._short(text, limit), is_error


def tool_call_args(session, tool_call_id):
    """Look up the arguments a tool call was made with, from session history.

    PyClaw yields ``tool_start`` before executing the tool and its event object
    has no ``args`` field. The assistant message that carries the call is
    already appended to the session by then, so read it from there.
    """
    if session is None or not tool_call_id:
        return None
    messages = getattr(session, "messages", None) or []
    for message in reversed(messages[-8:]):
        calls = getattr(message, "tool_calls", None)
        if calls is None and isinstance(message, dict):
            calls = message.get("tool_calls")
        for call in calls or []:
            if not isinstance(call, dict):
                continue
            if str(call.get("id") or "") != str(tool_call_id):
                continue
            arguments = (call.get("function") or {}).get("arguments")
            if isinstance(arguments, str):
                try:
                    return json.loads(arguments)
                except (TypeError, ValueError):
                    return arguments
            return arguments
    return None


async def run_agent(*args, **kwargs):
    """Run PyClaw, resetting working memory when a new tool session starts."""
    session = kwargs.get("session")
    if session is None and len(args) > 1:
        session = args[1]
    tools = kwargs.get("tools")
    if tools is None and len(args) > 3:
        tools = args[3]
    names = {getattr(tool, "name", "") for tool in (tools or [])}
    if names & WORKING_TOOL_NAMES:
        begin_session(getattr(session, "session_id", ""))
    async for event in _run_agent(*args, **kwargs):
        yield event


async def chat(prompt: str, session, tools, model, debug: bool = False) -> str:
    """Compatibility wrapper used by local_qwen_client.py.

    Routes to `opencode run` for the opencode provider, and to the PyClaw
    agent loop for every other provider (lmstudio, tokenharbor, openrouter).
    Returns the concatenated visible assistant text, with reasoning blocks
    stripped by _facade().ReasoningFilter.
    """
    if _facade()._is_opencode(model):
        full_text = ""
        async for kind, payload in stream_opencode(prompt, model, cont=OPENCODE_CONTINUE):
            if kind == "text": full_text += payload
            elif kind == "error": raise RuntimeError(payload)
        return full_text.strip()

    # PyClaw path: same event handling as the TUI's run_turn, but collecting
    # the final text into a single string for the caller.
    filt = _facade().ReasoningFilter(hold=(_facade().THINK_MODE != "stream"))
    parts: list[str] = []
    system = build_system_prompt(tools)
    async for event in run_agent(prompt=prompt, session=session, model=model,
                                 system_prompt=system, tools=tools):
        etype = str(getattr(event, "type", "") or "").lower()
        if debug:
            print(f"[event] {etype} {_facade()._short(_facade()._event_dict(event))}", flush=True)
        delta = _facade()._first(event, "delta", "text")
        if etype in _facade().TEXT_EVENTS and delta:
            visible = filt.feed(delta)
            if visible:
                parts.append(visible)
        elif etype in _facade().DONE_EVENTS:
            if delta and not parts:
                parts.append(filt.feed(delta))
            parts.append(filt.end_segment())
    parts.append(filt.end_segment())
    return "".join(parts).strip()

# ---------------------------------------------------------------------------
# Session & Events
# ---------------------------------------------------------------------------
SESSION_DIR = Path.home() / ".pyclaw" / "sessions"
SESSION_DIR.mkdir(parents=True, exist_ok=True)
SESSION_FILE = SESSION_DIR / "freeda.jsonl"

# Re-exported lazily (PEP 562): the leaves reach helpers back in this module,
# so top-level imports here would circularly break a direct leaf import.
_LEAF_NAMES = {'FACTORY_RE': 'freeda_app.cli.agent_tools', 'OPT_IN_MODULES': 'freeda_app.cli.agent_tools', 'PREFERRED_ORDER': 'freeda_app.cli.agent_tools', 'PYCLAW_MEMORY_TOOL_NAMES': 'freeda_app.cli.agent_tools', 'RISKY_NAME_WORDS': 'freeda_app.cli.agent_tools', 'SKIP_MODULES': 'freeda_app.cli.agent_tools', '_describe': 'freeda_app.cli.agent_tools', '_env_set': 'freeda_app.cli.agent_tools', '_no_required_args': 'freeda_app.cli.agent_tools', 'discover_tools': 'freeda_app.cli.agent_tools', 'select_tools': 'freeda_app.cli.agent_tools', 'OpenCodeProcessError': 'freeda_app.cli.agent_opencode', '_OpenCodeStalled': 'freeda_app.cli.agent_opencode', '_child_session_update': 'freeda_app.cli.agent_opencode', '_final_step': 'freeda_app.cli.agent_opencode', '_is_delegation_tool': 'freeda_app.cli.agent_opencode', '_is_opencode': 'freeda_app.cli.agent_opencode', '_part_delta': 'freeda_app.cli.agent_opencode', '_signal_process_group': 'freeda_app.cli.agent_opencode', '_step_reason': 'freeda_app.cli.agent_opencode', '_stop_process_tree': 'freeda_app.cli.agent_opencode', 'opencode_request_too_large': 'freeda_app.cli.agent_opencode', 'opencode_stderr_detail': 'freeda_app.cli.agent_opencode', 'split_attachments': 'freeda_app.cli.agent_opencode', 'strip_ansi': 'freeda_app.cli.agent_opencode', 'DEBUG': 'freeda_app.cli.agent_session', 'DEBUG_LOG': 'freeda_app.cli.agent_session', 'DONE_EVENTS': 'freeda_app.cli.agent_session', 'ERROR_EVENTS': 'freeda_app.cli.agent_session', 'ReasoningFilter': 'freeda_app.cli.agent_session', 'TEXT_EVENTS': 'freeda_app.cli.agent_session', 'THINK_MODE': 'freeda_app.cli.agent_session', 'TOOL_END': 'freeda_app.cli.agent_session', 'TOOL_START': 'freeda_app.cli.agent_session', '_event_dict': 'freeda_app.cli.agent_session', '_first': 'freeda_app.cli.agent_session', '_short': 'freeda_app.cli.agent_session', 'get_session': 'freeda_app.cli.agent_session'}


def __getattr__(name):
    leaf = _LEAF_NAMES.get(name)
    if leaf is not None:
        import importlib
        return getattr(importlib.import_module(leaf), name)
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def _facade():
    """This module as a module object: internal calls to the leaves'
    re-exported names resolve through the facade so tests that monkeypatch
    them keep working."""
    import sys
    return sys.modules[__name__]
