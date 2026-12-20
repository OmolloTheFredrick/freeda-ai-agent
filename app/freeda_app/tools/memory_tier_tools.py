"""M2 tool adapters for the long-term memory store.

The logic lives in :mod:`freeda_core.mem` (and, for episodes, in
:mod:`freeda_core.recall`); these are thin adapters. The new surface is
``remember`` / ``recall`` / ``memory_update`` / ``memory_inspect`` / ``forget``.

The legacy ``memory_add`` and ``memory_search`` names stay as logged aliases
(see ``freeda_memory.py``): ``memory_add`` maps to ``remember(kind='fact')``
and ``memory_search`` maps to ``recall(tiers=['long'])``.

Every call resolves the principal through ``access`` and fails closed; the
store is per principal, and scope is applied inside the FTS query.
"""
from __future__ import annotations

import os
import time
from typing import Any

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_core import access, mem, snapshot, working


def _principal() -> access.Principal:
    try:
        return access.current()
    except access.NoPrincipal:
        return access.OWNER_LOCAL


def _session() -> str:
    try:
        return working.session()
    except Exception:  # noqa: BLE001
        return ""


def _log_legacy(name: str, detail: str = "") -> None:
    suffix = f": {detail}" if detail else ""
    print(f"[freeda] legacy tool {name} used{suffix}", flush=True)


def _line(item: dict[str, Any]) -> str:
    flags = [item["kind"]]
    if item.get("status") and item["status"] != "active":
        flags.append(item["status"])
    if item.get("tainted"):
        flags.append("tainted")
    where = f" ({', '.join(flags)})"
    return f"[{item['id']}]{where} {item['text']}"


# --------------------------------------------------------------------------- remember

class RememberTool(BaseTool):
    name = "remember"
    description = (
        "Save one durable item to long-term memory. Use it when the owner says "
        "'remember that ...', states a lasting preference or fact, or after a "
        "lesson worth keeping. kind: fact, preference, lesson, event, intent or "
        "project_note. An explicit owner statement is active at once; an "
        "inference is only proposed for the owner to approve. An intent needs a "
        "trigger (project:<path>|keyword:<word>|date:<iso>) and fires once, then "
        "retires; set repeat=true to keep it. Arguments: kind, text, scope "
        "(optional), project (optional), trigger (optional), repeat (optional), "
        "ttl_days (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "kind": {"type": "string", "enum": list(mem.KINDS)},
            "text": {"type": "string"},
            "scope": {"type": "string"},
            "project": {"type": "string"},
            "trigger": {"type": "string"},
            "repeat": {"type": "boolean"},
            "ttl_days": {"type": "number"},
        },
        "required": ["kind", "text"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        text = str(args.get("text") or "").strip()
        if not text:
            return ToolResult.text("text is required", is_error=True)
        ttl_days = args.get("ttl_days")
        expires = None
        try:
            if ttl_days:
                expires = int(time.time() + float(ttl_days) * 86_400)
        except (TypeError, ValueError):
            expires = None
        try:
            item = mem.remember(
                _principal().id, kind=str(args.get("kind") or "fact"), text=text,
                scope=str(args.get("scope") or "") or mem.default_scope(),
                project=str(args.get("project") or ""),
                trigger=str(args.get("trigger") or ""), expires=expires,
                repeat=bool(args.get("repeat")),
                explicit=True)
        except ValueError as exc:
            return ToolResult.text(str(exc), is_error=True)
        if item.get("status") == "active":
            return ToolResult.text(f"Remembered [{item['id']}]: {item['text']}")
        return ToolResult.text(
            f"Noted as a proposal [{item['id']}] (pending approval): {item['text']}")


# --------------------------------------------------------------------------- recall

class RecallTool(BaseTool):
    name = "recall"
    description = (
        "Search memory and return ranked items with their pointers. tiers: "
        "'long' (stored items), 'episodes' (past turns and summaries), "
        "'working' (this session's notebook) or a comma list; default long+"
        "episodes. scope: auto, session, project or all. depth: summary or "
        "turns (episodes). Use it for 'what do you know about X', 'what did we "
        "decide', 'when did we'. Arguments: query, tiers (optional), scope "
        "(optional), k (optional), depth (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "tiers": {"type": "string"},
            "scope": {"type": "string"},
            "k": {"type": "integer", "default": 5},
            "depth": {"type": "string", "enum": ["summary", "turns"]},
        },
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query") or "").strip()
        if not query:
            return ToolResult.text("query is required", is_error=True)
        tiers = [t.strip().lower() for t in
                 str(args.get("tiers") or "long,episodes").split(",") if t.strip()]
        if "all" in tiers:
            tiers = ["long", "episodes", "working"]
        k = int(args.get("k") or 5)
        scope = str(args.get("scope") or "auto")
        depth = str(args.get("depth") or "summary")
        principal = _principal().id
        lines: list[str] = []
        used: list[str] = []

        if "long" in tiers:
            items = mem.search(principal, query, k=k,
                               scope=("all" if scope in ("auto", "all") else scope))
            if items:
                lines.append("Long-term memory:")
                for item in items:
                    why = f" [why: {item['why']}]" if item.get("why") else ""
                    lines.append("  " + _line(item) + why)
                used.extend(item["id"] for item in items)
        if "working" in tiers:
            block = working.get_text(principal, _session())
            if block and block != "working memory is empty":
                lines.append("Working notebook:")
                lines.extend("  " + ln for ln in block.splitlines() if ln.strip())
        if "episodes" in tiers:
            try:
                from freeda_core import recall as _recall

                found = _recall.session_recall(
                    principal, query, k=k, scope=scope, depth=depth,
                    session=_session())
                rows = found.get("results") or []
                if rows:
                    lines.append("Past episodes:")
                    for row in rows[:k]:
                        pointer = row.get("pointer") or ""
                        text = str(row.get("text") or "").strip().replace("\n", " ")
                        why = f" [why: {row['why']}]" if row.get("why") else ""
                        lines.append(f"  {pointer}: {text[:200]}{why}")
            except Exception:  # noqa: BLE001 - episodes are best effort
                pass

        if used:
            try:
                mem.note_shown(principal, used)
            except Exception:  # noqa: BLE001
                pass
        if not lines:
            return ToolResult.text(f"I found nothing on {query!r}.")
        return ToolResult.text("\n".join(lines))


# --------------------------------------------------------------------------- update / inspect / forget

class MemoryUpdateTool(BaseTool):
    name = "memory_update"
    description = (
        "Edit or supersede one stored item. Pass text to replace its wording "
        "(the old wording is not kept unless you supersede instead); pass status "
        "to change active/proposed/superseded/stale/rejected. Arguments: id, "
        "text (optional), status (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "text": {"type": "string"},
            "status": {"type": "string", "enum": list(mem.STATUSES)},
        },
        "required": ["id"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        mem_id = str(args.get("id") or "").strip()
        if not mem_id:
            return ToolResult.text("id is required", is_error=True)
        try:
            item = mem.update(_principal().id, mem_id,
                              text=args.get("text"),
                              status=args.get("status"))
        except ValueError as exc:
            return ToolResult.text(str(exc), is_error=True)
        if item is None:
            return ToolResult.text(f"no memory item {mem_id}", is_error=True)
        return ToolResult.text(f"Updated {_line(item)}")


class MemoryInspectTool(BaseTool):
    name = "memory_inspect"
    description = (
        "Show one memory item with its source, history and usage ('why did you "
        "say that'). Arguments: id, or query to inspect the best match."
    )
    parameters = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "query": {"type": "string"},
        },
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal().id
        mem_id = str(args.get("id") or "").strip()
        if not mem_id:
            query = str(args.get("query") or "").strip()
            if not query:
                return ToolResult.text("id or query is required", is_error=True)
            hits = mem.search(principal, query, k=1)
            if not hits:
                return ToolResult.text(f"I have nothing stored on {query!r}.")
            mem_id = hits[0]["id"]
        info = mem.inspect(principal, mem_id)
        if info is None:
            return ToolResult.text(f"no memory item {mem_id}", is_error=True)
        item = info["item"]
        created = (time.strftime("%Y-%m-%d", time.localtime(item["created"]))
                   if item["created"] else "unknown")
        last = (time.strftime("%Y-%m-%d", time.localtime(item["last_used"]))
                if item["last_used"] else "never")
        lines = [f"[{item['id']}] {item['kind']} ({item['status']}): {item['text']}",
                 f"scope: {item['scope']}"
                 + (f", project: {item['project']}" if item["project"] else "")
                 + f", salience: {item['salience']:.2f}"
                 + f", confidence: {item['confidence']:.2f}",
                 f"added {created}; used {item['use_count']} time(s), last used "
                 f"{last}; shown {item['shown_count']} time(s)"]
        if item["kind"] == "intent" and item["trigger"]:
            lines.append(f"trigger: {item['trigger']}"
                         + (" (repeats)" if item["repeat"] else " (fires once)"))
        if item["superseded_by"]:
            lines.append(f"superseded by: {item['superseded_by']}")
        for src in info["sources"]:
            note = src["note"] or ""
            turn = None
            if src["turn_id"]:
                try:
                    from freeda_core import archive

                    turn = archive.get_turn(principal, src["turn_id"])
                except Exception:  # noqa: BLE001 - a missing archive is fine
                    turn = None
            where = f" ({turn['pointer']})" if turn else ""
            said = ""
            if turn and turn.get("text"):
                said = ' you said: "' + " ".join(turn["text"].split())[:160] + '"'
            if note or turn:
                lines.append(f"source: {note or 'turn'}{where}{said}")
        history = ", ".join(f"{e['event']}" for e in info["history"])
        if history:
            lines.append(f"history: {history}")
        return ToolResult.text("\n".join(lines))


class ForgetTool(BaseTool):
    name = "forget"
    description = (
        "Forget matching items and the turns that mention them, across the "
        "memory store and the archive. Always previews first: call with no "
        "confirm to get counts, then call again with confirm=true to delete. "
        "Arguments: query or ids, confirm (bool)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "query": {"type": "string"},
            "ids": {"type": "array", "items": {"type": "string"}},
            "confirm": {"type": "boolean"},
        },
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal().id
        query = str(args.get("query") or "").strip()
        ids = [str(i) for i in (args.get("ids") or []) if i]
        if not query and not ids:
            return ToolResult.text("query or ids is required", is_error=True)
        confirm = bool(args.get("confirm"))
        if not confirm:
            preview = mem.forget(principal, query=query, ids=ids, confirm=False)
            counts = preview.get("preview") or {}
            return ToolResult.text(
                f"This removes {counts.get('items', 0)} memory item(s) and the "
                f"matching archived turns/summaries. Call again with confirm=true "
                f"to proceed.")
        result = mem.forget(principal, query=query, ids=ids, confirm=True)
        try:
            from freeda_core import archive

            cascade = archive.forget(principal, query=query, confirm=True)
        except Exception:  # noqa: BLE001 - the memory delete still stands
            cascade = {"turns": [], "summaries": []}
        return ToolResult.text(
            f"Forgot {len(result['items'])} memory item(s), "
            f"{len(cascade.get('turns') or [])} turn(s) and "
            f"{len(cascade.get('summaries') or [])} summary(ies).")


# --------------------------------------------------------------------------- inbox

class MemoryInboxListTool(BaseTool):
    name = "memory_inbox_list"
    description = (
        "List the memory proposals waiting to be reviewed (items Freeda "
        "inferred, and anything from a tainted turn). Each line is one proposal "
        "with its id, kind, tainted flag and a note of what it would supersede. "
        "Review them as a batch, then resolve each with memory_inbox_resolve. "
        "Arguments: none."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal().id
        items = mem.proposed(principal)
        if not items:
            return ToolResult.text("The memory inbox is empty.")
        lines = [f"{len(items)} proposal(s) waiting:"]
        for item in items:
            flags = [item["kind"]]
            if item.get("tainted"):
                flags.append("tainted")
            target = mem.pending_supersede(principal, item["id"])
            note = f" -- would supersede {target}" if target else ""
            lines.append(f"- [{item['id']}] ({', '.join(flags)}) {item['text']}{note}")
        return ToolResult.text("\n".join(lines))


class MemoryInboxResolveTool(BaseTool):
    name = "memory_inbox_resolve"
    description = (
        "Accept or reject one memory proposal by id. Accepting makes it active "
        "and, when the proposal came from a correction, supersedes the item it "
        "replaces (kept, linked, not deleted). Pass text to edit it while "
        "accepting. Arguments: id, accept (bool), text (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "id": {"type": "string"},
            "accept": {"type": "boolean"},
            "text": {"type": "string"},
        },
        "required": ["id", "accept"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal().id
        mem_id = str(args.get("id") or "").strip()
        if not mem_id:
            return ToolResult.text("id is required", is_error=True)
        if not args.get("accept"):
            item = mem.reject(principal, mem_id)
            if item is None:
                return ToolResult.text(f"no memory item {mem_id}", is_error=True)
            return ToolResult.text(f"Rejected [{mem_id}].")
        try:
            item = mem.accept(principal, mem_id, text=args.get("text"))
        except ValueError as exc:
            return ToolResult.text(str(exc), is_error=True)
        if item is None:
            return ToolResult.text(f"no memory item {mem_id}", is_error=True)
        target = mem.pending_supersede(principal, mem_id)
        if target:
            out = (f"Accepted [{item['id']}] and superseded {target}: "
                   f"{item['text']}")
        else:
            out = f"Accepted [{item['id']}]: {item['text']}"
        # §13.4: an accepted durable fact is promoted into master.md through the
        # memory_files writer with a source pointer. A tainted fact is queued as
        # a proposal instead, never committed.
        if item.get("kind") in mem.PROMOTABLE_KINDS:
            promotion = mem.promote(principal, mem_id)
            if promotion.get("promoted"):
                out += (f"\nPromoted into "
                        f"{os.path.basename(promotion['target'])} "
                        f"(source fact:{item['id']}).")
            elif promotion.get("reason") == "tainted":
                out += ("\nQueued a master.md proposal: the fact is tainted, "
                        "so it is never auto-promoted.")
        return ToolResult.text(out)


# --------------------------------------------------------------------------- snapshot

def _snapshot_text(result: dict[str, Any], *, scope: str, project: str) -> str:
    label = "Project chronicle" if scope == "project" else "Memory snapshot"
    if project:
        label += f" ({project})"
    note = {
        "cache": " (cached)",
        "stale": " (cached; refresh pending)",
        "pointers": " (refresh pending)",
    }.get(str(result.get("mode") or ""), "")
    body = str(result.get("text") or "").strip() or "(nothing to show yet)"
    return f"{label}{note}:\n{body}"


class MemorySnapshotTool(BaseTool):
    name = "memory_snapshot"
    description = (
        "A short, cached overview of everything Freeda remembers for the current "
        "principal: active facts plus fresh summaries, with pointers back to the "
        "source. Use it at the start of a session or when asked 'what do you know "
        "about me, us or this project'. It is scope-filtered, so a non-owner never "
        "sees owner-scoped material, and a hit is served from cache. scope: 'all' "
        "(default) or 'project'; pass project to scope it to one project. "
        "refresh=true forces a rebuild. Arguments: scope (optional), project "
        "(optional), refresh (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "scope": {"type": "string", "enum": ["all", "project"]},
            "project": {"type": "string"},
            "refresh": {"type": "boolean"},
        },
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal().id
        scope = str(args.get("scope") or "all")
        project = str(args.get("project") or "")
        try:
            result = snapshot.memory_snapshot(
                principal, scope=scope, project=project,
                refresh=bool(args.get("refresh")), background=True,
                summariser=snapshot.default_summariser())
        except Exception as exc:  # noqa: BLE001 - never break a turn
            return ToolResult.text(f"snapshot unavailable: {type(exc).__name__}",
                                   is_error=True)
        return ToolResult.text(_snapshot_text(result, scope=scope, project=project))


class MemoryChronicleTool(BaseTool):
    name = "project_chronicle"
    description = (
        "The chronicle of one project: its active facts and fresh segment "
        "summaries, cached like memory_snapshot and scoped to the project. Use it "
        "when asked 'what is the story of this project' or for a hand-over on a "
        "project. Arguments: project (required), refresh (optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "project": {"type": "string"},
            "refresh": {"type": "boolean"},
        },
        "required": ["project"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        principal = _principal().id
        project = str(args.get("project") or "").strip()
        if not project:
            return ToolResult.text("project is required", is_error=True)
        try:
            result = snapshot.memory_chronicle(
                principal, project=project, refresh=bool(args.get("refresh")),
                background=True, summariser=snapshot.default_summariser())
        except Exception as exc:  # noqa: BLE001 - never break a turn
            return ToolResult.text(f"chronicle unavailable: {type(exc).__name__}",
                                   is_error=True)
        return ToolResult.text(_snapshot_text(result, scope="project", project=project))

