"""Tool discovery and selection for the Freeda agent CLI.

Extracted from ``agent`` — the discovery configuration, scanning the tool
modules and the per-mode selection logic. The tool classes are reached back
in ``agent`` (which imports them all); the facade never imports this module
at module level, so neither import order can circularly break.
"""
from __future__ import annotations

import importlib
import inspect
import os
import pkgutil
import re

from freeda_core import career, sysinfo
from freeda_app.shared import recent_updates
from freeda_app.tools import app_tools

from freeda_app.cli.agent import (
    BaseTool,
    BriefGetTool,
    CalendarTool,
    CodeCancelTool,
    CodeDiffTool,
    CodePatchTool,
    CodeReadTool,
    CodeSearchTool,
    CodeStatusTool,
    CodeTaskTool,
    CompactNowTool,
    ContactsGetTool,
    ContactsSearchTool,
    ContactsSetTool,
    ContextPinTool,
    ContextStatusTool,
    EmailTool,
    ExaAgentTool,
    ExaFetchTool,
    ExaSearchTool,
    ForgetTool,
    GitStatusTool,
    IdentityAddTool,
    IdentityGetTool,
    JiraCreateTool,
    JiraGetTool,
    JiraSearchTool,
    ListAllSkillsTool,
    ListAllToolsTool,
    MODE_TOOL_NAMES,
    MasterGetTool,
    MasterSetTool,
    MediaControlTool,
    MemoryAddTool,
    MemoryChronicleTool,
    MemoryInboxListTool,
    MemoryInboxResolveTool,
    MemoryInspectTool,
    MemorySearchTool,
    MemorySnapshotTool,
    MemoryUpdateTool,
    MpesaTransactionsTool,
    NotificationsTool,
    ReachDoctorTool,
    ReachFormatTool,
    ReachTranscribeTool,
    RecallSessionListTool,
    RecallSessionReadTool,
    RecallSessionSearchTool,
    RecallTool,
    ReflectionGetTool,
    ReflectionRunTool,
    RelationshipGetTool,
    RelationshipSetTool,
    RememberTool,
    RemindersTool,
    SelfGetTool,
    SelfSetTool,
    SessionRecallTool,
    SessionSummariseTool,
    SimpleWebSearchTool,
    SkillAddTool,
    SkillReadTool,
    SkillStatsTool,
    SkillSuggestTool,
    SkillUsedTool,
    StatusGetTool,
    StatusSetTool,
    SwitchModeTool,
    SystemDiagnosticsTool,
    TaskPlannerTool,
    WorkingAddTool,
    WorkingClearTool,
    WorkingDoneTool,
    WorkingGetTool,
    WorkingMemoryAddTool,
    WorkingMemoryClearTool,
    WorkingMemoryGetTool,
    WorkingUpdateTool,
    code_native,
    current_mode,
    reload_tool_config,
    tools_pkg,
)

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
    # R1 recent-updates digest. Inert unless FREEDA_RECENT_UPDATES is on: the
    # tool is not registered at all, so no mode's allowlist can offer it.
    if recent_updates.enabled():
        from freeda_app.tools.recent_updates_tool import RecentUpdatesTool

        ordered.append(RecentUpdatesTool())
    # App control (FREEDA_APP_TOOL, default off): one tool to open, focus, close
    # and inspect the desktop apps, starting with the Jira widget. When the flag
    # is off it is not registered, so the toolset is unchanged.
    if app_tools.enabled():
        ordered.append(app_tools.AppTool())
    # Career agent (FREEDA_CAREER, default off): the tool is not registered at
    # all when the flag is off, so no mode's allowlist can offer it.
    if career.enabled():
        from freeda_app.integrations.career_tools import (CareerApplyTool, CareerBriefingTool,
                                  CareerJobsTool, CareerProfileTool, CareerTailorTool)

        ordered.extend([CareerProfileTool(), CareerJobsTool(), CareerBriefingTool(),
                        CareerTailorTool()])
        # Apply drives a real browser and submits, so it is separately gated
        # (FREEDA_CAREER_APPLY, default off).
        from freeda_app.integrations import career_browser

        if career_browser.enabled():
            ordered.append(CareerApplyTool())
    # System diagnostics (FREEDA_SYSTEM_TOOL, default off): read-only vitals from
    # the same collector the desktop System panel uses (freeda_core.sysinfo).
    # Off means the tool is not registered, so no mode's toolset changes.
    if sysinfo.enabled():
        ordered.append(SystemDiagnosticsTool())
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
    ordered.extend([StatusSetTool(), StatusGetTool(), NotificationsTool(), RemindersTool()])
    ordered.extend([TaskPlannerTool()])
    ordered.extend([CalendarTool()])
    # The owner's daily self-reflection ("what did I do today/yesterday?").
    ordered.extend([ReflectionRunTool(), ReflectionGetTool(), BriefGetTool()])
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

