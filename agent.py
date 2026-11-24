"""Freeda agent CLI (PyClaw + LM Studio / TokenHarbor / OpenRouter / OpenCode)."""
import asyncio
import dataclasses
import importlib
import inspect
import json
import os
import pkgutil
import re
import sys
from pathlib import Path

import pyclaw.agents.tools as tools_pkg
from pyclaw.agents.runner import run_agent as _run_agent
from pyclaw.agents.session import SessionManager
from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ModelConfig
from jira_tools import JiraSearchTool, JiraGetTool, JiraCreateTool
from email_tool import EmailTool
from reach_tools import ReachTranscribeTool, ReachFormatTool, ReachDoctorTool
from freeda_memory import MemorySearchTool, MemoryAddTool
from memory_tier_tools import (  # M2: long-term memory store; M4: inbox
    RememberTool, RecallTool, MemoryUpdateTool, MemoryInspectTool, ForgetTool,
    MemoryInboxListTool, MemoryInboxResolveTool,
    MemorySnapshotTool, MemoryChronicleTool,
)
from exa_tool import ExaSearchTool, ExaFetchTool, ExaAgentTool
from simple_web_search_tool import SimpleWebSearchTool
from mode_tool import SwitchModeTool
from media_control_tool import MediaControlTool
from mpesa_tool import MpesaTransactionsTool
from working_tools import (  # M0: per-session working memory
    WorkingAddTool, WorkingGetTool, WorkingUpdateTool, WorkingDoneTool,
    WorkingClearTool,
    ContextPinTool, ContextStatusTool,
    WorkingMemoryAddTool, WorkingMemoryGetTool, WorkingMemoryClearTool,
    begin_session,
)
from memory_file_tools import (
    MasterGetTool, MasterSetTool, ContactsSearchTool, ContactsGetTool,
    ContactsSetTool, RelationshipGetTool, RelationshipSetTool,
    SelfGetTool, SelfSetTool, IdentityGetTool, IdentityAddTool,
)
from session_tools import SessionSummariseTool
from recall_tools import (
    SessionSearchTool as RecallSessionSearchTool,
    SessionRecallTool,
    SessionReadTool as RecallSessionReadTool,
    SessionListTool as RecallSessionListTool,
)
from compaction_tools import CompactNowTool
from skill_tools import SkillReadTool, SkillAddTool, SkillUsedTool, prompt_block
from skill_connection_tools import SkillSuggestTool, SkillStatsTool
from meta_tools import ListAllToolsTool, ListAllSkillsTool
from status_tools import StatusSetTool, StatusGetTool
from reflection_tools import ReflectionRunTool, ReflectionGetTool
# Phase C2 (§22): native code mode's jailed project tools and code-task family.
from freeda_core.codetools import (
    CodeReadTool, CodeSearchTool, CodeDiffTool, GitStatusTool, CodePatchTool,
)
from code_task_tools import CodeTaskTool, CodeStatusTool, CodeCancelTool

# Mode logic lives in context.py, shared with assistant.py and the orb.
from context import (
    MODE_TOOL_NAMES, VALID_MODES,
    current_mode, label_for_mode, set_mode, tools_for_mode,
    reload_tool_config, code_native,
)

# Import the TUI implementation
from freeda_tui import FreedaTUI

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
# Tool Discovery
# ---------------------------------------------------------------------------
SKIP_MODULES = {"base", "registry", "namespace", "runtime_context", "mcp_wrapper"}
OPT_IN_MODULES = {"exec_tool", "process_tool", "browser_tool", "cron_tool", "message_tool", "social_tools", "send_file", "subagent_tools", "desktop_screenshot", "clipboard_tool", "memory_tools", "session_tools"}
RISKY_NAME_WORDS = ("exec", "bash", "shell", "process", "spawn", "kill", "browser", "cron", "send")
PREFERRED_ORDER = ("read", "write", "edit", "ls", "find", "grep", "web_fetch", "web_search")
FACTORY_RE = re.compile(r"^(create|build|make|load|get)_\w*tools?$")
PYCLAW_MEMORY_TOOL_NAMES = {
    "memory_search", "memory_add", "memory_get", "memory_update_preference",
    "memory_forget", "memory_stats",
}

def _env_set(name: str) -> set: return {x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()}

def _no_required_args(fn) -> bool:
    try: params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError): return False
    return all(p.default is not p.empty or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params)

def discover_tools():
    found, modules, skipped = {}, {}, []
    def add(tool, module_name):
        name = getattr(tool, "name", None)
        if isinstance(name, str) and name and name not in found:
            found[name] = tool
            modules[name] = module_name
    for info in pkgutil.walk_packages(tools_pkg.__path__, tools_pkg.__name__ + "."):
        short = info.name.rsplit(".", 1)[-1]
        if short in SKIP_MODULES: continue
        try: module = importlib.import_module(info.name)
        except Exception as exc:
            skipped.append((short, f"import failed: {type(exc).__name__}: {exc}"))
            continue
        for fname, fn in inspect.getmembers(module, inspect.isfunction):
            if fn.__module__ != module.__name__ or not FACTORY_RE.match(fname) or not _no_required_args(fn): continue
            try: made = fn()
            except Exception as exc:
                skipped.append((f"{short}.{fname}()", f"{type(exc).__name__}: {exc}"))
                continue
            for tool in (made if isinstance(made, (list, tuple)) else [made]):
                if isinstance(tool, BaseTool): add(tool, short)
        for cname, cls in inspect.getmembers(module, inspect.isclass):
            if (cls.__module__ != module.__name__ or cls is BaseTool or inspect.isabstract(cls) or not issubclass(cls, BaseTool)): continue
            if any(type(t) is cls for t in found.values()): continue
            try: add(cls(), short)
            except Exception as exc: skipped.append((f"{short}.{cname}", f"needs setup: {type(exc).__name__}: {exc}"))
    return found, modules, skipped

def select_tools(found: dict, modules: dict, mode: str = None):
    reload_tool_config()
    allow, exclude, only = _env_set("FREEDA_ALLOW"), _env_set("FREEDA_EXCLUDE"), _env_set("FREEDA_ONLY")
    active, left_out = {}, []
    for name, tool in found.items():
        lname, mod = name.lower(), modules[name]
        # Freeda's adapters use aimemory-mcp-server and recall/aimemory.db.
        # Exclude PyClaw's same-named and companion memory tools so search and
        # writes cannot silently land in ~/.pyclaw/workspace/memory.db instead.
        if lname in PYCLAW_MEMORY_TOOL_NAMES:
            continue
        if only:
            if lname in only: active[name] = tool
            continue
        if lname in exclude: continue
        opt_in = mod in OPT_IN_MODULES or any(w in lname for w in RISKY_NAME_WORDS)
        if opt_in and not any(a in lname or a in mod for a in allow):
            left_out.append((name, mod))
            continue
        active[name] = tool
    order = {n: i for i, n in enumerate(PREFERRED_ORDER)}
    ordered = [active[n] for n in sorted(active, key=lambda n: (order.get(n, len(order)), n))]
    # Always offer the mode switcher first (it still passes the per-mode filter).
    ordered.insert(0, SwitchModeTool())
    ordered.extend([JiraSearchTool(), JiraGetTool(), JiraCreateTool(), EmailTool(), MediaControlTool(),
                    MpesaTransactionsTool()])
    # Freeda memory tools
    ordered.extend([MemorySearchTool(), MemoryAddTool()])
    # M2 long-term memory store: the new surface beside the aliases above.
    ordered.extend([RememberTool(), RecallTool(), MemoryUpdateTool(),
                    MemoryInspectTool(), ForgetTool()])
    # M4 inbox: review the proposals the extractor queues.
    ordered.extend([MemoryInboxListTool(), MemoryInboxResolveTool()])
    # Phase 7 (§14): on-demand snapshot and project chronicle, cached with a TTL.
    ordered.extend([MemorySnapshotTool(), MemoryChronicleTool()])
    # Freeda contact / working-memory tools
    ordered.extend([
        MasterGetTool(), MasterSetTool(),
        ContactsSearchTool(), ContactsGetTool(), ContactsSetTool(),
        RelationshipGetTool(), RelationshipSetTool(),
        SelfGetTool(), SelfSetTool(),
        # Deprecated aliases, kept for one release and logged on use.
        IdentityGetTool(), IdentityAddTool(),
        # M0 working memory: the new surface plus the logged legacy aliases.
        WorkingAddTool(), WorkingGetTool(), WorkingUpdateTool(),
        WorkingDoneTool(), WorkingClearTool(),
        # M1 turn context.
        ContextPinTool(), ContextStatusTool(),
        WorkingMemoryAddTool(), WorkingMemoryGetTool(), WorkingMemoryClearTool(),
    ])
    # Freeda procedural memory: the reviewed skill catalog
    ordered.extend([SkillReadTool(), SkillAddTool(), SkillUsedTool(),
                    SkillSuggestTool(), SkillStatsTool()])
    # Freeda meta tools: self-inspection of the toolset and skill catalog
    ordered.extend([ListAllToolsTool(), ListAllSkillsTool()])
    # The owner's shared status line ("what is Fred doing?") for partner/family.
    ordered.extend([StatusSetTool(), StatusGetTool()])
    # The owner's daily self-reflection ("what did I do today/yesterday?").
    ordered.extend([ReflectionRunTool(), ReflectionGetTool()])
    # Freeda search tools
    ordered.extend([
        SimpleWebSearchTool(),    # Fast, built-in
        ExaSearchTool(),       # Semantic
        ExaFetchTool(),        # Deep page fetch
        ExaAgentTool(),        # Deep research agent
    ])
    # Agent Reach tools
    ordered.extend([
        ReachTranscribeTool(),
        ReachFormatTool(),
        ReachDoctorTool(),
    ])
    #Freeda session management tools
    ordered.extend([
        SessionSummariseTool(),
        # Phase 4: archive-backed recall takes over these names.
        RecallSessionListTool(),
        RecallSessionReadTool(),
        RecallSessionSearchTool(),
        SessionRecallTool(),
        # Phase 5: on-demand compaction.
        CompactNowTool(),
    ])
    # Phase C2 (§22): native code mode's direct project tools + the code-task
    # family. They are inert unless FREEDA_CODE_NATIVE=1 narrows a code turn to
    # the native toolset in combined_tools().
    ordered.extend([
        CodeReadTool(), CodeSearchTool(), CodeDiffTool(), GitStatusTool(),
        CodePatchTool(),
        CodeTaskTool(), CodeStatusTool(), CodeCancelTool(),
    ])

    # Deduplicate by name (keep first occurrence)
    seen_names = set()
    deduped = []
    for t in ordered:
        n = getattr(t, "name", "")
        if n in seen_names:
            continue
        seen_names.add(n)
        deduped.append(t)
    ordered = deduped

    mode = mode or current_mode()
    wanted = MODE_TOOL_NAMES.get(mode, MODE_TOOL_NAMES["chat"])
    if mode == "code" and code_native():
        # Native code mode (§22 C2) runs on PyClaw, so the code tools must clear
        # the empty mode allowlist; combined_tools() narrows them afterwards.
        wanted = None
    if wanted is not None:
        wanted_set = set(wanted)
        kept = []
        for tool in ordered:
            name = getattr(tool, "name", "")
            if name in wanted_set:
                kept.append(tool)
            else:
                left_out.append((name, f"mode:{mode}"))
        ordered = kept

    return ordered, sorted(left_out)

def _describe(tool, limit: int = 70) -> str:
    lines = (getattr(tool, "description", "") or "").strip().splitlines()
    return (lines[0] if lines else "")[:limit]

# ---------------------------------------------------------------------------
# Prompting & OpenCode
# ---------------------------------------------------------------------------
def _skills_block() -> str:
    """The always-loaded skill index (ids + "use when"), never full recipes."""
    try:
        return prompt_block()
    except Exception:
        return ""


def build_system_prompt(tools) -> str:
    listing = "\n".join(f"- `{t.name}`: {_describe(t)}" for t in tools)
    skills = _skills_block()
    return f"""\
You are Freeda, a precise executive assistant.

## Tool use (mandatory)
You have real tools. Use them. Never invent file contents, URLs, command output or page text.

Tools (use these exact names):
{listing}

Rules:
1. If a request needs a tool, call it immediately. Do not announce that you will call it.
2. Pick the tool whose description matches; chain tools when needed.
3. Think through the task as needed, then act. Do not reveal private chain-of-thought; in the final answer, give the conclusion and useful evidence, assumptions, or high-level steps. No fake tool results.
4. Never say you lack internet or file access: use the tools.
5. After a tool returns, answer using only that result. Keep routine replies brief; explain nontrivial results clearly and include the steps the user needs to understand what happened.
6. If a tool returns an error, say plainly that it failed and what that means; never claim or imply the action succeeded.
7. When the user states a standing preference or a lasting personal fact, save it with `master_set` (or `memory_add` for general recall); use `working_add` for session-only notes (Goal, Decisions, Constraints, Open items, Findings, Refs) and `working_get` to see where a task stands. Freeda's own principles and traits go through `self_set`, which is queued for the owner's approval. Do not ask permission first for the owner's own notes.
8. Before a multi-step task, check the skill list below if one is shown. When you work out a new repeatable procedure, record it with `skill_add`; it stays a draft until it is approved, so do not rely on it again yet.
{skills}
## CLI tools available via `exec`
- `agent-reach --help` — YouTube transcripts, Twitter/Reddit/XHS access, RSS, Exa search
- `yt-dlp <url> --dump-json` — YouTube video metadata and subtitles
- `mcporter call exa.web_search_exa query="..." numResults=5` — semantic web search
- `agent-reach doctor` — check which channels are working

When the user asks about a YouTube link, a Twitter/Reddit post, or semantic web search,
use `exec` to run the matching command above. Do not use `web_fetch` for these.

## Style
Lead with the answer. Be brief. Use Markdown. Refer to yourself as Freeda.
Never say "As an AI" or "I am a language model."
"""

WEB_TOOL_HINT = "\n\nThis request requires web_fetch. Call web_fetch now with the given URL. Do not answer until the tool result is available."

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

def _permission_proxy(on_notice=None):
    """A proxy that asks the user about OpenCode permissions, or None."""
    if OPENCODE_PERMISSIONS != "ask":
        return None
    try:
        import approvals
        if not approvals.has_sink():
            return None
        import opencode_permissions
        return opencode_permissions.start_proxy(on_notice=on_notice)
    except Exception as exc:
        print(f"[opencode] permission prompts unavailable, using defaults: {exc}", file=sys.stderr, flush=True)
        return None
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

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


async def stream_opencode(prompt: str, model: ModelConfig, cont: bool,
                          cwd: str | None = None, session: str | None = None,
                          principal: str = "", tier: str = ""):
    """Stream OpenCode JSONL events using Freeda's normalized event names.

    ``cwd`` runs OpenCode inside another project; ``session`` continues that
    exact session instead of the most recent one (``cont``). ``principal`` and
    ``tier`` are handed to the child as ``FREEDA_PRINCIPAL``/``FREEDA_TIER`` for
    its own logging only -- enforcement lives in the adapters (spec 22.1).
    """
    prompt, files = split_attachments(prompt)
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
    tool_index = 0
    # The last error OpenCode reported as a JSON event. A nonzero exit often
    # carries only a "continuing" warning on stderr; this is the real reason.
    provider_error = ""
    # Whole text already reported per text/reasoning part, so a cumulative
    # re-send is reduced to its new suffix (see ``_part_delta``).
    text_seen: dict[str, str] = {}
    reason_seen: dict[str, str] = {}

    async def handle_line(raw: bytes):
        nonlocal tool_index, provider_error
        line = raw.decode("utf-8", "replace").strip()
        if not line:
            return
        try:
            event = json.loads(line)
        except (TypeError, ValueError):
            # Older OpenCode builds may ignore --format and print plain text.
            yield ("text", strip_ansi(line) + "\n")
            return
        if not isinstance(event, dict):
            return

        kind = str(event.get("type", "")).lower().replace("-", "_")
        part = event.get("part") if isinstance(event.get("part"), dict) else {}
        state = part.get("state") if isinstance(part.get("state"), dict) else {}
        session_id = event.get("sessionID") or event.get("session_id")
        if session_id:
            yield ("session", str(session_id))

        if kind in {"text", "text_delta", "message_delta", "content_delta"}:
            part_text = part.get("text")
            if isinstance(part_text, str):
                key = str(part.get("id") or event.get("partID") or "text")
                text = _part_delta(text_seen, key, part_text)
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
                text = _part_delta(reason_seen, key, part_text)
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
        elif kind == "error":
            error = event.get("error") or event.get("message") or part.get("message") or event
            if isinstance(error, dict):
                error = error.get("message") or json.dumps(error, ensure_ascii=False)
            provider_error = f"opencode error: {error}"
            yield ("error", provider_error)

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
                        raise _OpenCodeStalled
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
                break
            last_output = loop.time()
            paused_at_output = proxy.paused_seconds() if proxy is not None else 0.0
            async for event in handle_line(line):
                yield event
        rc = await proc.wait()
        err = (await stderr_task).decode("utf-8", "replace")
        if rc != 0:
            detail = opencode_stderr_detail(err)[:300]
            if detail:
                yield ("error", f"opencode failed: {detail}")
            elif not provider_error:
                raise OpenCodeProcessError(
                    f"OpenCode exited with code {rc} without stderr output. "
                    "This points to a local OpenCode or saved-session failure, "
                    "not an API-key failure."
                )
            # Otherwise stderr held only warnings OpenCode said it was
            # continuing past, and the real error was already streamed as an
            # error event; keep that, rather than the misleading warning.
    except asyncio.TimeoutError:
        yield ("error", f"opencode timed out after {OPENCODE_TIMEOUT:.0f}s")
    except _OpenCodeStalled:
        yield ("error", f"opencode timed out: no output for {OPENCODE_IDLE_TIMEOUT:.0f}s")
    finally:
        # Runs on normal end, timeout, and cancellation (Stop). Cancellation
        # must actually terminate the child, or the OpenCode run keeps working
        # in the background after the UI says it stopped.
        if not stderr_task.done():
            stderr_task.cancel()
        if proxy is not None:
            proxy.close()
        if proc.returncode is None:
            try:
                proc.kill()
            except Exception:
                pass
            try:
                await proc.wait()
            except BaseException:
                pass

WORKING_TOOL_NAMES = {
    "working_add", "working_get", "working_update", "working_done",
    "working_clear", "context_pin", "context_status",
    "working_memory_add", "working_memory_get", "working_memory_clear",
}


def tool_result_text(result, limit=8000):
    """Flatten a PyClaw ``tool_end`` payload into ``(text, is_error)``."""
    if not isinstance(result, dict):
        return _short("" if result is None else result, limit), False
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
    return _short(text, limit), is_error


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
    stripped by ReasoningFilter.
    """
    if _is_opencode(model):
        full_text = ""
        async for kind, payload in stream_opencode(prompt, model, cont=OPENCODE_CONTINUE):
            if kind == "text": full_text += payload
            elif kind == "error": raise RuntimeError(payload)
        return full_text.strip()

    # PyClaw path: same event handling as the TUI's run_turn, but collecting
    # the final text into a single string for the caller.
    filt = ReasoningFilter(hold=(THINK_MODE != "stream"))
    parts: list[str] = []
    system = build_system_prompt(tools)
    async for event in run_agent(prompt=prompt, session=session, model=model,
                                 system_prompt=system, tools=tools):
        etype = str(getattr(event, "type", "") or "").lower()
        if debug:
            print(f"[event] {etype} {_short(_event_dict(event))}", flush=True)
        delta = _first(event, "delta", "text")
        if etype in TEXT_EVENTS and delta:
            visible = filt.feed(delta)
            if visible:
                parts.append(visible)
        elif etype in DONE_EVENTS:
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
DEBUG_LOG = Path.home() / ".pyclaw" / "freeda_debug.log"

def get_session(persist: bool = True) -> SessionManager:
    if persist:
        session = SessionManager.open(SESSION_FILE)
        if not SESSION_FILE.exists() or SESSION_FILE.stat().st_size == 0: session.write_header()
        return session
    return SessionManager.in_memory()

class ReasoningFilter:
    OPEN, CLOSE = "<think>", "</think>"
    def __init__(self, hold: bool) -> None:
        self.hold = hold
        self.reasoning_segments = 0
        self.reset()
    def reset(self) -> None:
        self.buf = ""
        self.inside = False
        self.decided = False
    @property
    def holding(self) -> bool: return self.hold and not self.decided
    @property
    def hiding(self) -> bool: return self.holding or self.inside
    @staticmethod
    def _partial(buf: str, tag: str) -> int:
        for n in range(min(len(tag) - 1, len(buf)), 0, -1):
            if tag.startswith(buf[-n:]): return n
        return 0
    def feed(self, text: str) -> str:
        self.buf += text
        out = []
        while True:
            if self.holding:
                i = self.buf.find(self.CLOSE)
                if i == -1: break
                self.buf = self.buf[i + len(self.CLOSE):]
                self.decided = True
                self.reasoning_segments += 1
                continue
            if self.inside:
                i = self.buf.find(self.CLOSE)
                if i == -1:
                    self.buf = self.buf[len(self.buf) - self._partial(self.buf, self.CLOSE):]
                    break
                self.buf = self.buf[i + len(self.CLOSE):]
                self.inside = False
                continue
            i, k = self.buf.find(self.OPEN), self.buf.find(self.CLOSE)
            if k != -1 and (i == -1 or k < i):
                out.append(self.buf[:k])
                self.buf = self.buf[k + len(self.CLOSE):]
                self.reasoning_segments += 1
                continue
            if i != -1:
                out.append(self.buf[:i])
                self.buf = self.buf[i + len(self.OPEN):]
                self.inside = True
                continue
            keep = max(self._partial(self.buf, self.OPEN), self._partial(self.buf, self.CLOSE))
            emit = self.buf[: len(self.buf) - keep]
            if emit: out.append(emit)
            self.buf = self.buf[len(self.buf) - keep:]
            break
        return "".join(out)
    def end_segment(self) -> str:
        rest = "" if self.inside else self.buf
        self.reset()
        return rest

THINK_MODE = os.environ.get("FREEDA_THINK_MODE", "hold").lower()
TEXT_EVENTS = {"message_update", "delta", "text_delta", "text", "content_delta"}
TOOL_START = {"tool_start", "tool_call", "tool_use", "tool_execution_start"}
TOOL_END = {"tool_result", "tool_end", "tool_execution_end"}
ERROR_EVENTS = {"error"}
DONE_EVENTS = {"done", "final", "message_complete", "turn_complete"}
DEBUG = os.environ.get("FREEDA_DEBUG") == "1"


def _first(event, *attrs):
    for a in attrs:
        value = getattr(event, a, None)
        if value:
            return value
    return None

def _event_dict(event) -> dict:
    for attr in ("model_dump", "dict"):
        fn = getattr(event, attr, None)
        if callable(fn):
            try:
                return fn()
            except Exception:
                pass
    return dict(getattr(event, "__dict__", {"repr": repr(event)}))

def _short(value, limit: int = 160) -> str:
    text = str(value)
    return text if len(text) <= limit else text[:limit] + "…"

# ---------------------------------------------------------------------------
# Main
# ---------------------------------------------------------------------------
async def main() -> None:
    if not sys.stdout.isatty():
        print("Freeda needs an interactive terminal.")
        return
    print("\033[2mStarting Freeda…\033[0m", flush=True)
    found, modules, skipped = discover_tools()
    tools, left_out = select_tools(found, modules)
    model = make_model()
    persist = os.environ.get("FREEDA_FRESH_SESSION", "0") != "1"
    session = get_session(persist=persist)
    await FreedaTUI(tools, left_out, model, session, persist).run()

if __name__ == "__main__":
    try: asyncio.run(main())
    except KeyboardInterrupt: pass
