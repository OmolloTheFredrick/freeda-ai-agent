"""Freeda agent REPL (PyClaw + LM Studio / TokenHarbor / OpenRouter / OpenCode).

What this does
  * Discovers tools from pyclaw.agents.tools: plain tool classes AND the
    create_*_tools() factories (e.g. create_memory_tools), then registers them
    in PyClaw's ToolRegistry.
  * Tools that act outside the chat (shell, browser, cron, messaging, ...) or
    need a backend (memory, sub-agents) are opt-in; everything else is on.
  * Hides Qwen's reasoning, including the "closing tag only" form that appears
    when the chat template supplies the opening <think> itself.
  * Reads ~/.pyclaw/pyclaw.json for the default provider and model.
  * Lets you pass extra ModelConfig fields (max tokens, thinking switch, ...)
    without editing code.
  * When the active provider is `opencode`, bypasses PyClaw entirely and calls
    the `opencode` CLI via subprocess (see _chat_opencode).

Environment variables
  FREEDA_ALLOW=exec,browser     opt in by tool name or module name (substring)
  FREEDA_EXCLUDE=grep,find      drop tools by name
  FREEDA_ONLY=read,ls,web_fetch use exactly these tools
  FREEDA_THINK_MODE=hold|stream hold (default): the model reasons first and only
                                closes the block with </think>, so hold text
                                until it closes. stream: thinking is off, so
                                stream everything (hides full <think> blocks).
  FREEDA_MAX_TOKENS=8192        passed to ModelConfig if it has max_tokens
  FREEDA_MODEL_EXTRA='{"...": ...}'  extra ModelConfig fields as JSON
  FREEDA_DEBUG=1                print raw agent events
  FREEDA_FRESH_SESSION=1        start with an empty in-memory session
  FREEDA_OPENCODE_TIMEOUT=600   seconds before the opencode subprocess is killed
"""
import asyncio
import dataclasses
import importlib
import inspect
import json
import os
import pkgutil
import re
import subprocess
import sys
from pathlib import Path

import pyclaw.agents.tools as tools_pkg
from pyclaw.agents.runner import run_agent
from pyclaw.agents.session import SessionManager
from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ModelConfig
from jira_tools import JiraSearchTool, JiraGetTool, JiraCreateTool

# ---------------------------------------------------------------------------
# Model (LM Studio / TokenHarbor / OpenRouter / OpenCode via ~/.pyclaw/pyclaw.json)
# ---------------------------------------------------------------------------
DEFAULT_MODEL_KWARGS = dict(
    provider="openai",
    model_id="qwen/qwen3.5-9b",
    api_key="lm-studio",
    base_url="http://localhost:1234/v1",
    temperature=0.3,
)


def model_fields() -> list:
    """Names ModelConfig accepts (pydantic, dataclass or plain class)."""
    fields = getattr(ModelConfig, "model_fields", None)
    if fields:
        return list(fields)
    if dataclasses.is_dataclass(ModelConfig):
        return [f.name for f in dataclasses.fields(ModelConfig)]
    try:
        return [p for p in inspect.signature(ModelConfig).parameters if p != "self"]
    except (TypeError, ValueError):
        return []


def load_pyclaw_config() -> dict:
    """Read ~/.pyclaw/pyclaw.json if it exists; otherwise return defaults."""
    cfg_path = Path.home() / ".pyclaw" / "pyclaw.json"
    if not cfg_path.exists():
        return DEFAULT_MODEL_KWARGS

    try:
        with open(cfg_path) as f:
            cfg = json.load(f)
    except (OSError, json.JSONDecodeError) as exc:
        print(f"[warn] Could not read {cfg_path}: {exc}. Falling back to LM Studio defaults.")
        return DEFAULT_MODEL_KWARGS

    defaults = cfg.get("agents", {}).get("defaults", {})
    provider_name = defaults.get("provider", "lmstudio")
    model_id = defaults.get("model", "qwen/qwen3.5-9b")

    providers = cfg.get("models", {}).get("providers", {})
    provider_cfg = providers.get(provider_name, {})

    if not provider_cfg:
        print(f"[warn] Provider '{provider_name}' not found in {cfg_path}. Falling back to LM Studio defaults.")
        return DEFAULT_MODEL_KWARGS

    # PyClaw always speaks the OpenAI protocol, so we hardcode "openai"
    # and just point it at the configured base_url. For "opencode" the
    # base_url is empty; _is_opencode() detects it by model_id prefix.
    return {
        "provider": "openai",
        "model_id": model_id,
        "api_key": provider_cfg.get("apiKey", "lm-studio"),
        "base_url": provider_cfg.get("baseUrl", ""),
        "temperature": 0.3,
    }


def make_model() -> "ModelConfig":
    kwargs = load_pyclaw_config()
    fields = model_fields()

    max_tokens = os.environ.get("FREEDA_MAX_TOKENS")
    if max_tokens:
        if "max_tokens" in fields:
            kwargs["max_tokens"] = int(max_tokens)
        else:
            print(f"[warn] ModelConfig has no max_tokens field (fields: {fields}); FREEDA_MAX_TOKENS ignored")

    extra = os.environ.get("FREEDA_MODEL_EXTRA")
    if extra:
        try:
            kwargs.update(json.loads(extra))
        except json.JSONDecodeError as exc:
            print(f"[warn] FREEDA_MODEL_EXTRA is not valid JSON: {exc}")

    # Filter to only fields the installed ModelConfig actually accepts
    if fields:
        kwargs = {k: v for k, v in kwargs.items() if k in fields}

    try:
        return ModelConfig(**kwargs)
    except Exception as exc:
        print(f"[error] Could not create ModelConfig with {sorted(kwargs)}: {exc}")
        raise


# ---------------------------------------------------------------------------
# Tool discovery
# ---------------------------------------------------------------------------
SKIP_MODULES = {"base", "registry", "namespace", "runtime_context", "mcp_wrapper"}
OPT_IN_MODULES = {
    "exec_tool", "process_tool", "browser_tool", "cron_tool", "message_tool",
    "social_tools", "send_file", "subagent_tools", "desktop_screenshot",
    "clipboard_tool", "memory_tools", "session_tools",
}
RISKY_NAME_WORDS = ("exec", "bash", "shell", "process", "spawn", "kill", "browser", "cron", "send")
PREFERRED_ORDER = ("read", "write", "edit", "ls", "find", "grep", "web_fetch", "web_search")
FACTORY_RE = re.compile(r"^(create|build|make|load|get)_\w*tools?$")


def _env_set(name: str) -> set:
    return {x.strip().lower() for x in os.environ.get(name, "").split(",") if x.strip()}


def _no_required_args(fn) -> bool:
    try:
        params = inspect.signature(fn).parameters.values()
    except (TypeError, ValueError):
        return False
    return all(p.default is not p.empty or p.kind in (p.VAR_POSITIONAL, p.VAR_KEYWORD) for p in params)


def discover_tools():
    """Returns (tools_by_name, module_by_name, skipped[(what, why)])."""
    found, modules, skipped = {}, {}, []

    def add(tool, module_name):
        name = getattr(tool, "name", None)
        if isinstance(name, str) and name and name not in found:
            found[name] = tool
            modules[name] = module_name

    for info in pkgutil.walk_packages(tools_pkg.__path__, tools_pkg.__name__ + "."):
        short = info.name.rsplit(".", 1)[-1]
        if short in SKIP_MODULES:
            continue
        try:
            module = importlib.import_module(info.name)
        except Exception as exc:
            skipped.append((short, f"import failed: {type(exc).__name__}: {exc}"))
            continue

        # 1) factories such as create_memory_tools(*, memory_manager=None, ...)
        for fname, fn in inspect.getmembers(module, inspect.isfunction):
            if fn.__module__ != module.__name__ or not FACTORY_RE.match(fname) or not _no_required_args(fn):
                continue
            try:
                made = fn()
            except Exception as exc:
                skipped.append((f"{short}.{fname}()", f"{type(exc).__name__}: {exc}"))
                continue
            for tool in (made if isinstance(made, (list, tuple)) else [made]):
                if isinstance(tool, BaseTool):
                    add(tool, short)

        # 2) plain tool classes that need no constructor arguments
        for cname, cls in inspect.getmembers(module, inspect.isclass):
            if (cls.__module__ != module.__name__ or cls is BaseTool
                    or inspect.isabstract(cls) or not issubclass(cls, BaseTool)):
                continue
            if any(type(t) is cls for t in found.values()):
                continue
            try:
                add(cls(), short)
            except Exception as exc:
                skipped.append((f"{short}.{cname}", f"needs setup: {type(exc).__name__}: {exc}"))
    return found, modules, skipped


def select_tools(found: dict, modules: dict):
    """Returns (active_tools, left_out[(name, module)])."""
    allow, exclude, only = _env_set("FREEDA_ALLOW"), _env_set("FREEDA_EXCLUDE"), _env_set("FREEDA_ONLY")
    active, left_out = {}, []
    for name, tool in found.items():
        lname, mod = name.lower(), modules[name]
        if only:
            if lname in only:
                active[name] = tool
            continue
        if lname in exclude:
            continue
        opt_in = mod in OPT_IN_MODULES or any(w in lname for w in RISKY_NAME_WORDS)
        if opt_in and not any(a in lname or a in mod for a in allow):
            left_out.append((name, mod))
            continue
        active[name] = tool
    order = {n: i for i, n in enumerate(PREFERRED_ORDER)}
    ordered = [active[n] for n in sorted(active, key=lambda n: (order.get(n, len(order)), n))]

    # Native Jira tools — always on; they read env vars at call time.
    ordered.extend([JiraSearchTool(), JiraGetTool(), JiraCreateTool()])
    return ordered, sorted(left_out)
    


def _describe(tool, limit: int = 70) -> str:
    lines = (getattr(tool, "description", "") or "").strip().splitlines()
    return (lines[0] if lines else "")[:limit]


def _schema_chars(tool) -> int:
    for attr in ("parameters", "input_schema", "schema", "json_schema"):
        value = getattr(tool, attr, None)
        if value is not None:
            return len(str(value)) + len(getattr(tool, "description", "") or "")
    return len(getattr(tool, "description", "") or "") + 80


# ---------------------------------------------------------------------------
# Prompt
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
6. If a tool fails, say so in one sentence and stop.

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


WEB_TOOL_HINT = (
    "\n\nThis request requires web_fetch. Call web_fetch now with the given URL. "
    "Do not answer until the tool result is available."
)


def expects_tool(prompt: str, names: set) -> str:
    lower = prompt.lower()
    if "web_fetch" in names and any(k in lower for k in ("http://", "https://", "webpage", "web page")):
        return "web_fetch"
    return ""


# ---------------------------------------------------------------------------
# OpenCode detection and subprocess path
# ---------------------------------------------------------------------------
OPENCODE_TIMEOUT = float(os.environ.get("FREEDA_OPENCODE_TIMEOUT", "600"))


def _is_opencode(model: ModelConfig) -> bool:
    """True when the active provider is `opencode` (model_id starts with 'opencode/' or base_url is literally 'opencode')."""
    mid = (model.model_id or "").lower()
    base = (model.base_url or "").lower().strip()
    return mid.startswith("opencode/") or base == "opencode"


async def _chat_opencode(prompt: str, model: ModelConfig, debug: bool) -> str:
    """Run `opencode run --model <full-slug> <prompt>` and return its stdout."""
    # OpenCode expects the full identifier including the "opencode/" prefix.
    cli_model = model.model_id

    cmd = ["opencode", "run", "--model", cli_model, prompt]
    if debug:
        print(f"[opencode] {' '.join(cmd)}", flush=True)

    try:
        proc = await asyncio.to_thread(
            subprocess.run,
            cmd,
            capture_output=True,
            text=True,
            timeout=OPENCODE_TIMEOUT,
        )
    except subprocess.TimeoutExpired:
        print(f"\n[opencode] timed out after {OPENCODE_TIMEOUT:.0f}s", flush=True)
        return ""
    except FileNotFoundError:
        print("\n[opencode] 'opencode' CLI not found on PATH", flush=True)
        return ""

    if debug:
        print(f"[opencode] rc={proc.returncode}", flush=True)
        if proc.stderr:
            print(f"[opencode stderr] {proc.stderr[:500]}", flush=True)

    if proc.returncode != 0:
        print(f"\n[opencode] failed: {proc.stderr[:300]}", flush=True)
        return ""

    answer = (proc.stdout or "").strip()
    if answer:
        print(answer, flush=True)
    return answer
# ---------------------------------------------------------------------------
# Session
# ---------------------------------------------------------------------------
SESSION_DIR = Path.home() / ".pyclaw" / "sessions"
SESSION_DIR.mkdir(parents=True, exist_ok=True)
SESSION_FILE = SESSION_DIR / "freeda.jsonl"


def get_session(persist: bool = True) -> SessionManager:
    if persist:
        session = SessionManager.open(SESSION_FILE)
        if not SESSION_FILE.exists() or SESSION_FILE.stat().st_size == 0:
            session.write_header()
        return session
    return SessionManager.in_memory()


# ---------------------------------------------------------------------------
# Reasoning filter
# ---------------------------------------------------------------------------
class ReasoningFilter:
    """Removes Qwen reasoning from a streamed assistant message."""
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
    def holding(self) -> bool:
        return self.hold and not self.decided

    @property
    def hiding(self) -> bool:
        return self.holding or self.inside

    @staticmethod
    def _partial(buf: str, tag: str) -> int:
        for n in range(min(len(tag) - 1, len(buf)), 0, -1):
            if tag.startswith(buf[-n:]):
                return n
        return 0

    def feed(self, text: str) -> str:
        self.buf += text
        out = []
        while True:
            if self.holding:
                i = self.buf.find(self.CLOSE)
                if i == -1:
                    break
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
            if emit:
                out.append(emit)
            self.buf = self.buf[len(self.buf) - keep:]
            break
        return "".join(out)

    def end_segment(self) -> str:
        rest = "" if self.inside else self.buf
        self.reset()
        return rest


class Status:
    """A transient dim '(thinking...)' marker, erased once real output arrives."""
    TEXT = "(thinking...)"

    def __init__(self) -> None:
        self.shown = False

    def on(self) -> None:
        if not self.shown and sys.stdout.isatty():
            print(f"\033[2m{self.TEXT}\033[0m", end="", flush=True)
            self.shown = True

    def off(self) -> None:
        if self.shown:
            n = len(self.TEXT)
            print("\b" * n + " " * n + "\b" * n, end="", flush=True)
            self.shown = False


# ---------------------------------------------------------------------------
# Event handling
# ---------------------------------------------------------------------------
THINK_MODE = os.environ.get("FREEDA_THINK_MODE", "hold").lower()
TEXT_EVENTS = {"message_update", "delta", "text_delta", "text", "content_delta"}
TOOL_START = {"tool_start", "tool_call", "tool_use", "tool_execution_start"}
TOOL_END = {"tool_result", "tool_end", "tool_execution_end"}
ERROR_EVENTS = {"error"}
DONE_EVENTS = {"done", "final", "message_complete", "turn_complete"}
KNOWN = TEXT_EVENTS | TOOL_START | TOOL_END | ERROR_EVENTS | DONE_EVENTS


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
    return text if len(text) <= limit else text[:limit] + "..."


_unknown_seen: set = set()
_reasoning_tip_shown = False


async def chat(prompt: str, session, tools, model, debug: bool = False) -> str:
    global _reasoning_tip_shown

    # --- OpenCode branch: bypass PyClaw entirely ---
    if _is_opencode(model):
        return await _chat_opencode(prompt, model, debug)

    names = {t.name for t in tools}
    system = build_system_prompt(tools)
    needed = expects_tool(prompt, names)
    if needed:
        system += WEB_TOOL_HINT

    filt = ReasoningFilter(hold=(THINK_MODE != "stream"))
    status = Status()
    parts: list = []
    tool_calls = 0

    def show(text: str) -> None:
        if text:
            status.off()
            parts.append(text)
            print(text, end="", flush=True)

    def end_segment() -> None:
        show(filt.end_segment())
        status.off()

    async for event in run_agent(
        prompt=prompt, session=session, model=model, system_prompt=system, tools=tools
    ):
        etype = str(getattr(event, "type", "") or "").lower()
        if debug:
            status.off()
            print(f"\n[event] {etype} {_short(_event_dict(event))}", flush=True)

        delta = _first(event, "delta", "text")
        name = _first(event, "name", "tool_name")

        if etype in TEXT_EVENTS and delta:
            out = filt.feed(delta)
            if filt.hiding and not out:
                status.on()
            show(out)
        elif etype in TOOL_START and name:
            end_segment()
            tool_calls += 1
            args = _first(event, "args", "arguments", "input")
            print(f"\n[tool] {name}" + (f" {_short(args, 100)}" if args else "") + " ...", flush=True)
        elif etype in TOOL_END and name:
            print(f"[tool done] {name}", flush=True)
        elif etype in ERROR_EVENTS:
            end_segment()
            print(f"\n[error] {_first(event, 'error', 'message') or _short(_event_dict(event))}", flush=True)
        elif etype in DONE_EVENTS:
            if delta and not parts:
                show(filt.feed(delta))
            end_segment()
        elif etype and etype not in KNOWN and etype not in _unknown_seen:
            _unknown_seen.add(etype)
            print(f"\n[note] unhandled event type {etype!r} - use /debug to see its fields", flush=True)

    end_segment()
    print()
    if needed and tool_calls == 0:
        print(f"[hint] that looked like a {needed} request but the model answered without calling "
              "any tool. Reasoning usually eats the token budget first (see notes on thinking).", flush=True)
    if filt.reasoning_segments and not _reasoning_tip_shown:
        _reasoning_tip_shown = True
        print("[tip] the model is reasoning before every reply. Turning thinking off in LM Studio "
              "(then FREEDA_THINK_MODE=stream) makes tool calls faster and more reliable.", flush=True)
    return "".join(parts)


# ---------------------------------------------------------------------------
# REPL
# ---------------------------------------------------------------------------
def print_tools(tools, left_out, skipped, modules=None) -> None:
    print(f"Tools ({len(tools)} active): {[t.name for t in tools]}")
    approx = sum(_schema_chars(t) for t in tools) // 4
    print(f"  ~{approx} tokens of tool definitions are sent with every request "
          "(the provider's context length must comfortably exceed this).")
    if left_out:
        shown = ", ".join(f"{n} ({m})" for n, m in left_out)
        print(f"  Opt-in (not loaded): {shown}")
        print("    enable with FREEDA_ALLOW=<tool or module name>, e.g. FREEDA_ALLOW=exec,memory")
    for what, why in skipped:
        print(f"  Not loaded: {what} - {why}")


async def main() -> None:
    found, modules, skipped = discover_tools()
    tools, left_out = select_tools(found, modules)
    model = make_model()
    debug = os.environ.get("FREEDA_DEBUG") == "1"
    session = get_session(persist=os.environ.get("FREEDA_FRESH_SESSION", "0") != "1")

    print("Freeda is online.")
    print(f"Model:   {model.provider}/{model.model_id}   (reasoning filter: {THINK_MODE})")
    print(f"Session: {session.session_id}")
    print(f"ModelConfig fields: {model_fields()}")
    print_tools(tools, left_out, skipped)
    print("Commands: /tools  /debug  exit\n")

    while True:
        try:
            prompt = input("You: ").strip()
        except (EOFError, KeyboardInterrupt):
            print("\nGoodbye.")
            break

        low = prompt.lower()
        if low in {"exit", "quit"}:
            print("Goodbye.")
            break
        if not prompt:
            continue
        if low == "/tools":
            print_tools(tools, left_out, skipped)
            continue
        if low == "/debug":
            debug = not debug
            print(f"event debug: {'on' if debug else 'off'}")
            continue

        print("Freeda: ", end="", flush=True)
        try:
            await chat(prompt, session=session, tools=tools, model=model, debug=debug)
        except Exception as exc:
            print(f"\nPyClaw error: {type(exc).__name__}: {exc}")
        print()


if __name__ == "__main__":
    asyncio.run(main())