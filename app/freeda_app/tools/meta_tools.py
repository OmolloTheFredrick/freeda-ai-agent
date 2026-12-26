"""Meta tools: let Freeda inspect her own toolset and skill catalog.

Two read-only tools that answer "what can I do?" without anyone having to read
the logs:

  * ``list_all_tools``  - every tool, grouped into active / blocked-by-mode /
                          not-opted-in, so Freeda can say "I have that, but it
                          is only available in work mode".
  * ``list_all_skills`` - every skill in the catalog with its "use when" line,
                          drafts included, so she can decide whether to load
                          one with ``skill_read``.

Both are offered in chat and plan modes (see ``context.py`` and
``freeda_tools.json``) so self-inspection keeps working even when the rest of
the toolset is restricted.
"""
from __future__ import annotations

from typing import Any, Dict, List, Tuple

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult


def _first_line(text: str, limit: int = 80) -> str:
    lines = (text or "").strip().splitlines()
    return lines[0][:limit] if lines else "(no description)"


def _modes_enabling(name: str, mode_names: Dict[str, Any], valid_modes: Tuple[str, ...]) -> List[str]:
    """Modes whose allowlist includes ``name`` (a ``None`` allowlist means "all")."""
    return [m for m in valid_modes if mode_names.get(m) is None or name in mode_names[m]]


# ---------------------------------------------------------------------------
# Tool 1: every tool, by availability
# ---------------------------------------------------------------------------
class ListAllToolsTool(BaseTool):
    name = "list_all_tools"
    description = (
        "Return every tool Freeda has access to, grouped by whether it is active "
        "in the current mode or blocked by the mode filter. Use this when the "
        "user asks 'what can you do' or 'do you have a tool for X', or when you "
        "suspect a tool exists but is not available right now (for example, one "
        "that only works in work mode). Arguments: none."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        # Imported here so the agent can import this module at discovery time
        # without a circular import.
        from freeda_app.cli import agent
        from freeda_app.runtime.context import MODE_TOOL_NAMES, VALID_MODES
        from freeda_app.shared import surface

        # The mode of the device that asked (the phone's mode is not the Mac's).
        here = surface.active()
        mode = here.mode()
        try:
            found, modules, _skipped = agent.discover_tools()
            active, left_out = agent.select_tools(found, modules, mode=mode)
        except Exception as exc:  # noqa: BLE001 - surface the reason, never fail silently
            return ToolResult.text(f"could not introspect the toolset: {exc}", is_error=True)

        mode_blocked = [name for name, why in left_out if str(why).startswith("mode:")]
        opt_in_blocked = [(name, why) for name, why in left_out if not str(why).startswith("mode:")]
        total = len(active) + len(mode_blocked) + len(opt_in_blocked)

        lines = [
            f"Tools available to Freeda: {total} "
            f"(on {here.label}, current mode: {mode})",
            "",
            f"## Active in this mode ({len(active)})",
        ]
        if active:
            lines += [f"- `{t.name}` — {_first_line(getattr(t, 'description', ''))}" for t in active]
        else:
            lines.append("_(none)_")

        if mode_blocked:
            lines += ["", f"## Installed, but blocked by the current mode ({len(mode_blocked)})"]
            for name in sorted(mode_blocked):
                modes = _modes_enabling(name, MODE_TOOL_NAMES, VALID_MODES)
                lines.append(f"- `{name}` — available in: {', '.join(modes) if modes else 'no mode'}")

        if opt_in_blocked:
            lines += ["", f"## Installed, but not opted in ({len(opt_in_blocked)})"]
            lines += [f"- `{name}` — {why}" for name, why in sorted(opt_in_blocked)]

        # Principal policy (Phase 1): what this caller may actually use, and why.
        import freeda_core.access as access
        import freeda_core.policy as policy
        try:
            principal = access.current()
        except access.NoPrincipal:
            principal = access.OWNER_LOCAL
        _allowed, policy_blocked = policy.filter_tools(
            sorted({t.name for t in active}),
            mode=mode, principal=principal, config=access.load_config())
        if policy_blocked:
            lines += ["", f"## Blocked for this principal ({len(policy_blocked)})"]
            lines += [f"- `{name}` — {d.gate}: {d.reason}"
                      for name, d in sorted(policy_blocked)]

        return ToolResult.text("\n".join(lines))


# ---------------------------------------------------------------------------
# Tool 2: every skill, drafts included
# ---------------------------------------------------------------------------
class ListAllSkillsTool(BaseTool):
    name = "list_all_skills"
    description = (
        "Return every skill in the catalog with its 'use when' line, drafts "
        "included. Unlike the skill index injected into the system prompt (which "
        "lists active skills only), this shows drafts too. Use this when the user "
        "asks 'what have you learned' or 'do you know how to X', or before "
        "starting a task that might match a known procedure. Arguments: none."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        try:
            from freeda_app.tools import skill_tools
        except ImportError:
            return ToolResult.text("skill catalog is not available", is_error=True)

        try:
            rows = skill_tools.all_skills()
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(f"could not read the skill catalog: {exc}", is_error=True)

        if not rows:
            return ToolResult.text("No skills recorded yet.")

        def is_active(skill: Dict[str, Any]) -> bool:
            return skill["fields"].get("status") == skill_tools.STATUS_ACTIVE

        active = [(scope, s) for scope, s in rows if is_active(s)]
        drafts = [(scope, s) for scope, s in rows if not is_active(s)]

        def block(scope: str, skill: Dict[str, Any]) -> List[str]:
            status = skill["fields"].get("status", skill_tools.STATUS_DRAFT)
            fields = skill["fields"]
            out = [f"### `{skill['id']}` ({status}, {scope})"]
            if fields.get("use when"):
                out.append(f"**Use when:** {fields['use when']}")
            if fields.get("learned"):
                out.append(f"**Learned:** {fields['learned']}")
            return out

        lines = [f"Skills available to Freeda: {len(rows)} ({len(active)} active, {len(drafts)} draft)"]
        if active:
            lines += ["", f"## Active ({len(active)})"]
            for scope, skill in active:
                lines += block(scope, skill) + [""]
        if drafts:
            lines += ["", f"## Drafts awaiting review ({len(drafts)})", "_Not offered as proven recipes until approved._"]
            for scope, skill in drafts:
                lines += block(scope, skill) + [""]

        return ToolResult.text("\n".join(lines).rstrip())
