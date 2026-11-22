"""M6 tool adapters: ``skill_suggest`` and ``skill_stats``.

The logic lives in :mod:`freeda_core.skill_match`; these are thin adapters, in
the same style as :mod:`memory_tier_tools`. They never write the catalog: a
candidate or revision is *shown*, and saving it still goes through
``skill_add``'s approval card.
"""
from __future__ import annotations

import time
from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, skill_match


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _stamp(ts: int) -> str:
    if not ts:
        return "never"
    return time.strftime("%Y-%m-%d", time.localtime(ts))


def _proposal_line(proposal: dict[str, Any]) -> str:
    evidence = [item for item in proposal.get("evidence") or [] if item]
    why = f" Last failure: {evidence[-1]}" if evidence else ""
    return (f"- {proposal['id']}: failed the last {proposal['failures']} run(s). "
            f"Propose a revision with skill_add / skill_revise; the active recipe "
            f"is unchanged.{why}")


class SkillSuggestTool(BaseTool):
    name = "skill_suggest"
    description = (
        "Suggest the right procedure for a task before you start. Returns (1) "
        "active skills whose 'use when' matches the task, so you can skill_read "
        "one instead of re-deriving it; (2) matching drafts awaiting review; and "
        "(3) candidate procedures seen in 3+ sessions, with the episode pointers "
        "that evidence them. Candidates are not saved: if one is worth keeping, "
        "draft it with skill_add. Arguments: task (string, required)."
    )
    parameters = {
        "type": "object",
        "properties": {"task": {"type": "string"}},
        "required": ["task"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        task = str(args.get("task") or "").strip()
        if not task:
            return ToolResult.text("task is required", is_error=True)
        found = skill_match.suggest(task, principal=_principal().id)
        lines: list[str] = []

        for item in found["matches"]:
            lines.append(
                f"- active: {item['id']} ({item['scope']}) - use when: "
                f"{item['use_when']} -- call skill_read before you start")
        for item in found["drafts"]:
            lines.append(
                f"- draft: {item['id']} ({item['scope']}) - use when: "
                f"{item['use_when']} -- not reusable until approved")
        for candidate in found["candidates"]:
            evidence = ", ".join(candidate["evidence"])
            lines.append(
                f"- candidate ({candidate['repeats']} sessions): "
                f"{' -> '.join(candidate['steps'])} -- evidence: {evidence}")

        if not lines:
            return ToolResult.text(
                "No saved skill, draft or repeated procedure matches that task. "
                "Work it out, then record it with skill_add if it will recur.")
        header = f"Skill suggestions for: {task}"
        return ToolResult.text("\n".join([header] + lines))


class SkillStatsTool(BaseTool):
    name = "skill_stats"
    description = (
        "Show how each skill has actually performed: uses, successes, failures, "
        "last used and whether it needs revision. A skill whose last two runs "
        "failed is flagged with a revision proposal; nothing is changed here. "
        "Arguments: id (optional; omit for every skill)."
    )
    parameters = {
        "type": "object",
        "properties": {"id": {"type": "string"}},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        skill_id = str(args.get("id") or "").strip()
        rows = skill_match.stats(skill_id=skill_id)
        proposals = {item["id"]: item for item in skill_match.proposals()}

        lines: list[str] = []
        for row in rows:
            line = (f"- {row['id']}: {row['uses']} use(s), "
                    f"{row['successes']} success, {row['failures']} failed, "
                    f"{row['partial']} partial, last used {_stamp(row['last_used'])}")
            if row["id"] in proposals:
                line += " -- needs revision"
            lines.append(line)

        if not rows and not skill_id:
            return ToolResult.text("No skill has been used yet, so there are no stats.")
        if not rows:
            return ToolResult.text(
                f"No recorded uses for '{skill_id}'. If it exists, it may never "
                "have run; check with skill_read.")

        for proposal in proposals.values():
            if skill_id and proposal["id"] != skill_id:
                continue
            lines.append(_proposal_line(proposal))
        return ToolResult.text("\n".join(lines))