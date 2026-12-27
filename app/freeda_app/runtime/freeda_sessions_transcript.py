"""Render a PyClaw transcript for display.

The read path extracted from :mod:`freeda_app.runtime.freeda_sessions`:
error-row folding, context rows, attachment stripping, reasoning and
prompt-detail merge, per-turn metrics, and :func:`read_transcript` itself.
freeda_sessions re-exports the public names so consumers are unchanged.
"""
from __future__ import annotations

import json
import re
import time
from pathlib import Path
from typing import Any

from freeda_app.runtime.freeda_sessions import (
    MAX_ITEMS,
    MAX_RESULT_CHARS,
    _content_text,
    _entries,
    describe,
    heuristic_title,
    record,
)

def _timeline_error(message: dict[str, Any]) -> bool:
    """True when PyClaw marked this tool message as failed.

    The runner stores no ``is_error`` field on the message itself, but it does
    attach a ``tool_result`` timeline entry whose summary ends in ``": error"``.
    """
    for entry in message.get("timeline") or []:
        if not isinstance(entry, dict):
            continue
        activity = entry.get("activity") or {}
        if not isinstance(activity, dict):
            continue
        if str(activity.get("summary") or "").rstrip().endswith(": error"):
            return True
    return False


def _context_for(info: dict[str, Any], items: list[dict[str, Any]],
                 stored: dict[str, Any]) -> dict[str, Any] | None:
    """Return the stored context usage, or estimate one from the transcript.

    Live turns store the provider's real usage (see ``set_context``).  A
    transcript written before that existed has none, so we estimate from the
    text it contains and mark the result ``estimated`` so the UI can say so.
    """
    context = stored.get("context")
    if isinstance(context, dict) and context:
        return context
    text = "\n".join(
        str(item.get("text") or item.get("result") or "")
        for item in items
        if isinstance(item, dict)
    )
    if not text.strip():
        return None
    try:
        from freeda_app.runtime import context_utils

        used = context_utils.estimate_tokens(text)
        context = context_utils.context_info(str(info.get("provider") or ""), "", used)
    except Exception as exc:  # noqa: BLE001 - a missing gauge is not fatal
        print(f"[freeda] could not estimate context: {type(exc).__name__}: {exc}",
              flush=True)
        return None
    context["estimated"] = True
    return context


def _without_attachments(text: str) -> str:
    """Prompt text minus the workspace's trailing <attachments> block."""
    try:
        from freeda_app.runtime import attachments

        visible, files = attachments.split(text)
    except Exception:
        return text
    if files and not visible.strip():
        names = ", ".join(f.get("name") or "file" for f in files[:3])
        return f"[attached {names}]"
    return visible


def _with_reasoning(order: list[dict[str, Any]], path: Path) -> list[dict[str, Any]]:
    """Put each turn's saved reasoning back where the model produced it."""
    from freeda_app.runtime import reasoning_store

    saved = reasoning_store.load(path.stem)
    out: list[dict[str, Any]] = []
    turn: list[dict[str, Any]] = []
    segments: list[dict[str, Any]] = []

    def flush() -> None:
        tools_seen = 0
        pending = sorted(segments, key=lambda seg: int(seg.get("tools_before") or 0))
        last_text = max((i for i, it in enumerate(turn) if it["kind"] == "assistant"), default=len(turn))
        for index, it in enumerate(turn):
            while pending and (
                (it["kind"] == "tool" and int(pending[0].get("tools_before") or 0) <= tools_seen)
                or (index == last_text and it["kind"] == "assistant")
            ):
                out.append({"kind": "reasoning", "text": str(pending.pop(0).get("text") or "")})
            out.append(it)
            if it["kind"] == "tool":
                tools_seen += 1
        out.extend({"kind": "reasoning", "text": str(seg.get("text") or "")} for seg in pending)

    for item in order:
        if item["kind"] == "user":
            flush()
            turn, segments = [], saved.get(item.pop("_anchor", ""), [])
            out.append(item)
        else:
            turn.append(item)
    flush()
    return out


def _with_prompt_details(order: list[dict[str, Any]], path: Path) -> list[dict[str, Any]]:
    """Attach captured details and backfill injection text recoverable from history."""
    try:
        from freeda_app.runtime import prompt_store
        saved = prompt_store.load(path.stem)
    except Exception:
        saved = {}
    journal_details: list[tuple[str, dict[str, str]]] = []
    try:
        from freeda_app.runtime import live_turn
        for turn in live_turn.session_history(None, path.stem):
            detail = saved.get(f"turn:{turn.get('id')}")
            prompt = str(turn.get("prompt") or "")
            if detail and prompt:
                journal_details.append((prompt, detail))
    except Exception:
        pass

    def journal_detail(prompt: str):
        try:
            from freeda_core import inject
            key = inject.request(prompt).casefold().strip()
        except Exception:
            key = prompt.casefold().strip()
        for original, detail in journal_details:
            try:
                from freeda_core import inject
                other = inject.request(original).casefold().strip()
            except Exception:
                other = original.casefold().strip()
            if key and (key == other or (len(key) >= 48 and key in other)
                        or (len(other) >= 48 and other in key)):
                return detail
        return None

    for item in order:
        if item.get("kind") != "user":
            continue
        detail = saved.get(str(item.get("_anchor") or ""))
        if not detail:
            detail = journal_detail(str(item.get("text") or ""))
        if not detail:
            try:
                from freeda_app.runtime import prompt_store
                detail = prompt_store.backfill_legacy(
                    path.stem, str(item.get("_anchor") or ""), str(item.get("text") or ""))
            except Exception:
                detail = {}
        if detail:
            item["prompt_details"] = detail
    return order


def read_transcript(path: Path, max_items: int = MAX_ITEMS, *,
                    cursor: int = 0, turns_per_page: int = 8) -> dict[str, Any]:
    """Group a transcript into display items for the workspace chat area.

    Items are ``{"kind": "user"|"assistant", "text": str}`` and
    ``{"kind": "tool", "name", "args", "result", "error"}``.  Tool results are
    paired with the call that produced them so a card can show both.
    """
    entries = _entries(path)
    items: list[dict[str, Any]] = []
    pending: dict[str, dict[str, Any]] = {}
    order: list[dict[str, Any]] = []

    for entry in entries:
        if entry.get("type") != "message":
            continue
        message = entry.get("message") or {}
        role = message.get("role")
        if role == "user":
            text = _content_text(message.get("content")).strip()
            if text:
                order.append({"kind": "user", "text": text,
                              "_anchor": str(entry.get("id") or ""),
                              "_ts": _entry_timestamp(entry)})
        elif role == "assistant":
            text = _content_text(message.get("content")).strip()
            if text:
                order.append({"kind": "assistant", "text": text,
                              "_ts": _entry_timestamp(entry),
                              "_model": message.get("model") or entry.get("model") or ""})
            for call in message.get("tool_calls") or []:
                if not isinstance(call, dict):
                    continue
                function = call.get("function") or {}
                raw = function.get("arguments")
                args: Any = raw
                if isinstance(raw, str):
                    try:
                        args = json.loads(raw)
                    except json.JSONDecodeError:
                        args = {"arguments": raw}
                item = {
                    "kind": "tool",
                    "name": str(function.get("name") or "tool"),
                    "args": args if isinstance(args, dict) else {"arguments": args},
                    "result": "",
                    "error": False,
                }
                if call.get("id"):
                    pending[str(call["id"])] = item
                order.append(item)
        elif role == "tool":
            item = pending.get(str(message.get("tool_call_id")))
            if item is not None:
                text = _content_text(message.get("content"))
                if len(text) > MAX_RESULT_CHARS:
                    text = text[:MAX_RESULT_CHARS] + "\n\u2026 (truncated)"
                item["result"] = text
                if _timeline_error(message):
                    item["error"] = True

    order = _with_prompt_details(order, path)
    order = _with_reasoning(order, path)
    info = describe(path, entries)
    _attach_turn_metrics(order, info["id"])
    user_positions = [i for i, item in enumerate(order) if item.get("kind") == "user"]
    total_turns = len(user_positions)
    try:
        shown = max(0, min(total_turns, int(cursor)))
    except (TypeError, ValueError):
        shown = 0
    try:
        page_turns = max(1, int(turns_per_page))
    except (TypeError, ValueError):
        page_turns = 8
    end_turn = total_turns - shown
    start_turn = max(0, end_turn - page_turns)
    start_item = user_positions[start_turn] if start_turn < end_turn else 0
    end_item = user_positions[end_turn] if end_turn < total_turns else len(order)
    items = order[start_item:end_item] if total_turns else order[-max_items:]
    has_more = start_turn > 0
    stored = record(info["id"])
    return {
        "name": path.name,
        "id": info["id"],
        "provider": info["provider"],
        "title": str(stored.get("title") or "") or heuristic_title(info["first_prompt"]),
        "turns": info["turns"],
        "items": items,
        "truncated": has_more,
        "total_items": len(order),
        "cursor": total_turns - start_turn,
        "has_more": has_more,
        "loaded_messages": len(items),
        "context": _context_for(info, items, stored),
    }


def _entry_timestamp(entry: dict[str, Any]) -> float:
    try:
        return float(entry.get("ts") or entry.get("timestamp") or 0.0)
    except (TypeError, ValueError):
        return 0.0


def _attach_turn_metrics(items: list[dict[str, Any]], session_id: str) -> None:
    """Attach persisted model, throughput and completion time to each reply."""
    metric_rows: list[dict[str, Any]] = []
    if session_id:
        try:
            from freeda_app.runtime import usage_metrics

            metric_rows = [row for row in usage_metrics.turns()
                           if row.get("sid") == session_id
                           and str(row.get("src") or "") not in {"opencode", "copilot", "codex"}]
        except Exception:
            metric_rows = []
    used_rows: set[int] = set()
    user_positions = [i for i, item in enumerate(items) if item.get("kind") == "user"]
    for turn_index, start in enumerate(user_positions):
        end = user_positions[turn_index + 1] if turn_index + 1 < len(user_positions) else len(items)
        replies = [item for item in items[start + 1:end] if item.get("kind") == "assistant"]
        if not replies:
            continue
        reply = replies[-1]
        prompt_at = float(items[start].get("_ts") or 0.0)
        finished_at = float(reply.get("_ts") or 0.0)
        candidates = sorted(
            (abs(float(row.get("ts") or 0.0) - finished_at), index, row)
            for index, row in enumerate(metric_rows) if index not in used_rows
        )
        distance, metric_index, metric = candidates[0] if candidates else (0.0, -1, {})
        if metric_index >= 0 and (not finished_at or distance < 3600):
            used_rows.add(metric_index)
        model = str(reply.get("_model") or "")
        if isinstance(reply.get("_model"), dict):
            raw_model = reply["_model"]
            model = "/".join(str(raw_model.get(key) or "") for key in ("provider", "id") if raw_model.get(key))
        provider, model_id = str(metric.get("prov") or ""), str(metric.get("model") or "")
        if provider and model_id:
            model = f"{provider}/{model_id}"
        elif model_id:
            model = model_id
        tps = float(metric.get("tps") or 0.0)
        estimated = False
        if tps <= 0 and finished_at > prompt_at > 0:
            try:
                from freeda_app.runtime import context_utils

                output_tokens = int(metric.get("out") or context_utils.estimate_tokens(reply.get("text") or ""))
                tps = context_utils.tokens_per_second(output_tokens, finished_at - prompt_at)
                estimated = tps > 0
            except Exception:
                pass
        reply["turn_meta"] = {"model": model, "tps": tps,
                              "response_at": finished_at or float(metric.get("ts") or 0.0),
                              "tps_estimated": estimated}
    for item in items:
        item.pop("_ts", None)
        item.pop("_model", None)

