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
from email_tool import SendEmailTool
from freeda_memory import MemorySearchTool, MemoryAddTool
from exa_tool import ExaSearchTool, ExaFetchTool, ExaAgentTool
from simple_web_search_tool import SimpleWebSearchTool
from mode_tool import SwitchModeTool
from identity_tools import (
    IdentityGetTool, ContactsSearchTool, ContactsGetTool,
    WorkingMemoryAddTool, WorkingMemoryGetTool, WorkingMemoryClearTool,
    begin_session,
)

# Mode logic lives in context.py, shared with assistant.py and the orb.
from context import (
    MODE_TOOL_NAMES, VALID_MODES,
    current_mode, label_for_mode, set_mode, tools_for_mode,
    reload_tool_config,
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

def open_memory_manager(workspace):
    """Open a PyClaw MemoryManager whose SQLite handle is thread-safe.

    PyClaw opens the memory store on whichever thread builds the tool set, but
    runs the tools on the agent loop thread. Freeda builds its tools inside an
    executor worker (`LocalLMClient._run_pyclaw` offloads the blocking
    `get_tools` call), so SQLite's default ``check_same_thread=True`` rejected
    every ``memory_*`` call with "SQLite objects created in a thread can only
    be used in that same thread".

    The store therefore hands out one connection per thread instead of sharing
    a single handle. WAL mode (already enabled) makes concurrent per-thread
    connections safe.
    """
    import threading
    from pyclaw.memory.store import MemoryStore
    from pyclaw.memory.manager import MemoryManager

    class _ThreadLocalStore(MemoryStore):
        def __init__(self, db_path):
            # Must exist before super().__init__, which assigns self._conn.
            self._local = threading.local()
            self._all = []
            self._all_lock = threading.Lock()
            super().__init__(db_path)

        @property
        def _conn(self):
            conn = getattr(self._local, "conn", None)
            if conn is None:
                # Opens through MemoryStore.open(), whose `self._conn = ...`
                # lands in the setter below and so is local to this thread.
                MemoryStore.open(self)
                conn = self._local.conn
            return conn

        @_conn.setter
        def _conn(self, value):
            self._local.conn = value
            if value is not None:
                with self._all_lock:
                    self._all.append(value)

        def close(self):
            with self._all_lock:
                conns, self._all = self._all, []
            for conn in conns:
                try:
                    conn.close()
                except Exception:
                    pass
            self._local = threading.local()

    class _Manager(MemoryManager):
        def _init_components(self):
            super()._init_components()
            store = _ThreadLocalStore(self._workspace_dir / "memory.db")
            self._store = store
            self._long_term_memory._store = store

    manager = _Manager(workspace_dir=workspace)
    manager.open()
    return manager


def select_tools(found: dict, modules: dict, mode: str = None):
    reload_tool_config()
    allow, exclude, only = _env_set("FREEDA_ALLOW"), _env_set("FREEDA_EXCLUDE"), _env_set("FREEDA_ONLY")
    active, left_out = {}, []
    for name, tool in found.items():
        lname, mod = name.lower(), modules[name]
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
    ordered.extend([JiraSearchTool(), JiraGetTool(), JiraCreateTool(), SendEmailTool()])
    # Freeda memory tools
    ordered.extend([MemorySearchTool(), MemoryAddTool()])
    # Freeda contact / working-memory tools
    ordered.extend([
        IdentityGetTool(), ContactsSearchTool(), ContactsGetTool(),
        WorkingMemoryAddTool(), WorkingMemoryGetTool(), WorkingMemoryClearTool(),
    ])
    # Freeda search tools
    ordered.extend([
        SimpleWebSearchTool(),    # Fast, built-in
        ExaSearchTool(),       # Semantic
        ExaFetchTool(),        # Deep page fetch
        ExaAgentTool(),        # Deep research agent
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

    # Configure pyclaw memory tools with a persistent store
    from pyclaw.agents.tools.memory_tools import create_memory_tools
    from pathlib import Path
    workspace = Path.home() / ".pyclaw" / "workspace"
    workspace.mkdir(parents=True, exist_ok=True)
    memory_manager = open_memory_manager(workspace)
    configured_memory = create_memory_tools(memory_manager=memory_manager)
    # Replace unconfigured pyclaw memory tools with configured ones
    memory_tool_names = {t.name for t in configured_memory}
    ordered = [t for t in ordered if getattr(t, "name", "") not in memory_tool_names]
    ordered.extend(configured_memory)

    mode = mode or current_mode()
    wanted = MODE_TOOL_NAMES.get(mode, MODE_TOOL_NAMES["chat"])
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
def build_system_prompt(tools) -> str:
    listing = "\n".join(f"- `{t.name}`: {_describe(t)}" for t in tools)
    return f"""\
You are Freeda, a precise executive assistant.

## Tool use (mandatory)
You have real tools. Use them. Never invent file contents, URLs, command output or page text.

Tools (use these exact names):
{listing}

Rules:
1. If a request needs a tool, call it immediately. Do not announce that you will call it.
2. Pick the tool whose description matches; chain tools when needed.
3. Keep any reasoning to a couple of sentences, then act. No step-by-step plans, no fake tool results.
4. Never say you lack internet or file access: use the tools.
5. After a tool returns, answer briefly using only that result.
6. If a tool returns an error, say plainly that it failed and what that means; never claim or imply the action succeeded.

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
OPENCODE_CONTINUE = os.environ.get("FREEDA_OPENCODE_CONTINUE", "1") != "0"
ANSI_RE = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]|\x1b\][^\x07\x1b]*(?:\x07|\x1b\\)")

def strip_ansi(text: str) -> str: return ANSI_RE.sub("", text)

def _is_opencode(model: ModelConfig) -> bool:
    mid = (getattr(model, "model_id", "") or "").lower()
    base = (getattr(model, "base_url", "") or "").lower().strip()
    return mid.startswith("opencode/") or base == "opencode"

async def stream_opencode(prompt: str, model: ModelConfig, cont: bool):
    import codecs
    cmd = ["opencode", "run", "--model", model.model_id]
    if cont: cmd.append("--continue")
    cmd.append(prompt)
    try:
        proc = await asyncio.create_subprocess_exec(*cmd, stdin=asyncio.subprocess.DEVNULL, stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
    except FileNotFoundError:
        yield ("error", "'opencode' CLI not found on PATH")
        return
    loop = asyncio.get_running_loop()
    deadline = loop.time() + OPENCODE_TIMEOUT
    decoder = codecs.getincrementaldecoder("utf-8")("replace")
    stderr_task = asyncio.ensure_future(proc.stderr.read())
    try:
        while True:
            remaining = deadline - loop.time()
            if remaining <= 0: raise asyncio.TimeoutError
            chunk = await asyncio.wait_for(proc.stdout.read(2048), remaining)
            if not chunk: break
            text = decoder.decode(chunk)
            if text: yield ("text", text)
        rc = await proc.wait()
        err = (await stderr_task).decode("utf-8", "replace")
        if rc != 0:
            detail = strip_ansi(err or f"exit code {rc}").strip()[:300]
            yield ("error", f"opencode failed: {detail}")
    except asyncio.TimeoutError:
        yield ("error", f"opencode timed out after {OPENCODE_TIMEOUT:.0f}s")
    finally:
        if proc.returncode is None:
            try: proc.kill(); await proc.wait()
            except Exception: pass
        if not stderr_task.done(): stderr_task.cancel()

WORKING_TOOL_NAMES = {"working_memory_add", "working_memory_get", "working_memory_clear"}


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