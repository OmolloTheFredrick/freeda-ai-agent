"""Transcript item construction and weaving for the project service.
Extracted methods of ``_OpenCodeProjectService``."""
from __future__ import annotations

import base64
import urllib.error
import urllib.request
import json
import os
import re
import time
import traceback
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional, Tuple


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def _tool_item(cls, part: dict[str, Any]) -> dict[str, Any]:
    state = part.get("state") if isinstance(part.get("state"), dict) else {}
    status = str(state.get("status") or "").lower()
    result = ""
    content = state.get("content")
    if isinstance(content, list):
        chunks = [
            str(c.get("text"))
            for c in content
            if isinstance(c, dict) and isinstance(c.get("text"), str)
        ]
        result = "\n".join(chunks)
    elif isinstance(state.get("output"), str):
        result = state["output"]
    error = status in {"error", "failed", "aborted"} or bool(state.get("error"))
    if state.get("error"):
        result = _facade()._oc_error_text(state.get("error"))
    return {
        "kind": "tool",
        "id": str(part.get("id") or ""),
        "name": str(part.get("name") or "tool"),
        "args": state.get("input") if isinstance(state.get("input"), dict) else {},
        "result": result,
        "error": error,
        "status": status or "unknown",
    }


def _transcript_items(cls, messages: list[Any]) -> list[dict[str, Any]]:
    """Fold OpenCode message records into the workspace's transcript items."""
    items: list[dict[str, Any]] = []
    turn_started_at = 0.0
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        mtype = str(msg.get("type") or "").lower()
        if mtype == "user":
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                meta = msg.get("metadata")
                text = meta.get("displayText") if isinstance(meta, dict) else ""
            files = cls._user_files(msg)
            if (isinstance(text, str) and text.strip()) or files:
                item = {"kind": "user", "text": text if isinstance(text, str) else ""}
                if isinstance(msg.get("prompt_details"), dict):
                    item["prompt_details"] = msg["prompt_details"]
                elif isinstance(text, str):
                    recovered = cls._recover_opencode_prompt_details(text)
                    if recovered:
                        item["prompt_details"] = recovered
                if files:
                    item.update(id=str(msg.get("id") or ""), files=files)
                items.append(item)
                turn_started_at = cls._created(msg)
        elif mtype == "assistant":
            message_id = str(msg.get("id") or "")
            text_ord = 0
            reason_ord = 0
            final_text_item: Optional[dict[str, Any]] = None
            for part in msg.get("content") or []:
                if not isinstance(part, dict):
                    continue
                ptype = str(part.get("type") or "").lower()
                if ptype == "reasoning":
                    text = part.get("text")
                    if isinstance(text, str) and text.strip():
                        items.append({"kind": "reasoning", "text": text,
                                      "key": f"reason:{message_id}:{reason_ord}"})
                    reason_ord += 1
                elif ptype == "text":
                    text = part.get("text")
                    if isinstance(text, str) and text.strip():
                        final_text_item = {"kind": "assistant", "text": text,
                                           "key": f"text:{message_id}:{text_ord}"}
                        items.append(final_text_item)
                    text_ord += 1
                elif ptype == "tool":
                    items.append(cls._tool_item(part))
                elif ptype:
                    items.append({"kind": "event", "label": ptype,
                                  "payload": part})
            if final_text_item is not None:
                stamp = msg.get("time") if isinstance(msg.get("time"), dict) else {}
                created_ms = int(stamp.get("created") or 0)
                completed_ms = int(stamp.get("completed") or created_ms)
                elapsed = max(0.0, (completed_ms - created_ms) / 1000.0)
                token_usage = msg.get("tokens") if isinstance(msg.get("tokens"), dict) else {}
                output_tokens = int(token_usage.get("output") or 0)
                if not output_tokens:
                    try:
                        from freeda_app.runtime import context_utils
                        output_tokens = context_utils.estimate_tokens(final_text_item["text"])
                    except Exception:
                        output_tokens = 0
                try:
                    from freeda_app.runtime import context_utils
                    tps = context_utils.tokens_per_second(output_tokens, elapsed)
                except Exception:
                    tps = 0.0
                final_text_item["turn_meta"] = {
                    "model": _facade()._oc_model_label(msg.get("model")),
                    "tps": tps,
                    "tps_estimated": not bool(token_usage.get("output")),
                    "response_at": completed_ms / 1000.0 if completed_ms else cls._created(msg),
                }
            label = cls._assistant_status(msg)
            if label:
                # The backend/model/token line, not a step status: it renders
                # as the attribution chip below the turn, so the fold keeps
                # reading `Completed`/`Failed` rather than this line.
                items.append({"kind": "status", "label": label, "attribution": True})
            if msg.get("error"):
                cls._push_unique(items, _facade()._oc_error_item(msg["error"], msg.get("retry")))
        elif mtype == "compaction":
            if str(msg.get("status") or "completed") == "failed":
                cls._push_unique(items, _facade()._oc_error_item(msg.get("error") or "Context compaction failed"))
            else:
                items.append(_facade()._oc_compaction_item(msg))
        elif mtype == "idle":
            outcome = str(msg.get("outcome") or "").strip()
            if outcome == "failed":
                cls._push_unique(items, _facade()._oc_error_item(msg.get("error") or "The run failed"))
            elif outcome == "interrupted":
                cls._push_unique(items, _facade()._oc_error_item({"type": "aborted"}))
            elif outcome and outcome.lower() not in {"success", "succeeded", "completed"}:
                items.append({"kind": "status", "label": outcome})
        elif mtype == "model-switched":
            label = _facade()._oc_model_label(msg.get("model"))
            prev = _facade()._oc_model_label(msg.get("previous"))
            if label and label != prev:
                items.append({"kind": "notice", "tone": "info", "icon": "cpu",
                              "label": f"Model → {label}",
                              "detail": f"was {prev}" if prev else ""})
        elif mtype == "agent-switched":
            agent = str(msg.get("agent") or "")
            if agent and agent != str(msg.get("previous") or ""):
                items.append({"kind": "notice", "tone": "info", "icon": "bot",
                              "label": f"Agent → {agent}", "detail": ""})
        elif mtype == "synthetic":
            notice = _facade()._oc_synthetic_notice(msg.get("text"))
            if notice:
                items.append(notice)
        elif mtype == "woven":
            woven = cls._woven_items(msg)
            if msg.get("role") == "user":
                turn_started_at = cls._created(msg)
            else:
                response_at = cls._created(msg)
                replies = [item for item in woven if item.get("kind") == "assistant"]
                if replies:
                    reply = replies[-1]
                    try:
                        from freeda_app.runtime import context_utils
                        out_tokens = context_utils.estimate_tokens(reply.get("text") or "")
                        tps = context_utils.tokens_per_second(
                            out_tokens, response_at - turn_started_at)
                    except Exception:
                        tps = 0.0
                    reply["turn_meta"] = {
                        "model": str(msg.get("model") or ""), "tps": tps,
                        "tps_estimated": tps > 0,
                        "response_at": response_at,
                    }
            items.extend(woven)
        elif mtype:
            items.append({"kind": "event", "label": mtype, "payload": msg})
    return items


def _recover_opencode_prompt_details(text: str) -> dict[str, str]:
    """Recover legacy details only when the saved native prompt has our markers."""
    current = "CURRENT USER REQUEST — THIS IS THE TASK FOR THIS TURN."
    background = "HISTORICAL CONTEXT — BACKGROUND ONLY."
    if current not in text or background not in text:
        return {}
    before_current, _, _request = text.partition(current)
    system, _, injected = before_current.partition(background)
    if not system.strip():
        return {}
    return {
        "system_prompt": system.strip(),
        "system_label": "Recovered from the saved OpenCode prompt",
        "system_note": "Recovered from this turn's stored OpenCode request.",
        "injected_prompt": injected.strip(),
    }


def _woven_items(cls, msg: dict[str, Any]) -> list[dict[str, Any]]:
    """Render a canonical code turn, retaining its reasoning and tools."""
    text = str(msg.get("text") or "")
    if msg.get("role") == "user":
        return [{"kind": "user", "text": text,
                 "prompt_details": msg.get("prompt_details") or {}}] if text.strip() else []
    name = cls._BACKEND_NAMES.get(str(msg.get("backend") or ""),
                                  str(msg.get("backend") or "another agent").title())
    blocks = msg.get("blocks") if isinstance(msg.get("blocks"), list) else []
    tool_blocks = [b for b in blocks if isinstance(b, dict) and b.get("type") == "tool"]
    tools = tool_blocks or msg.get("tools") or []
    bits = [name, str(msg.get("model") or "")]
    if tools:
        bits.append(f"{len(tools)} tool{'s' if len(tools) != 1 else ''}")
    items: list[dict[str, Any]] = []
    if blocks:
        text_ord = reason_ord = 0
        for block in blocks:
            if not isinstance(block, dict):
                continue
            kind = str(block.get("type") or "")
            if kind == "text" and str(block.get("text") or "").strip():
                items.append({"kind": "assistant", "text": str(block["text"]),
                              "key": f"text:{msg.get('id')}:{text_ord}"})
                text_ord += 1
            elif kind == "reasoning" and str(block.get("text") or "").strip():
                items.append({"kind": "reasoning", "text": str(block["text"]),
                              "key": f"reason:{msg.get('id')}:{reason_ord}"})
                reason_ord += 1
            elif kind == "narration" and str(block.get("text") or "").strip():
                items.append({"kind": "narration", "text": str(block["text"]),
                              "label": "Narration"})
            elif kind == "tool":
                items.append({"kind": "tool", "id": str(block.get("id") or ""),
                              "name": str(block.get("name") or "tool"),
                              "args": block.get("args") or {},
                              "result": block.get("result") or "",
                              "error": bool(block.get("error")),
                              "status": str(block.get("status") or "unknown")})
            elif kind == "compaction":
                items.append({"kind": "compaction",
                              "summary": str(block.get("summary") or ""),
                              "meta": str(block.get("meta") or "")})
            elif kind == "event":
                label = str(block.get("label") or "Event")
                if not label.startswith(("Model ·", "Model →")):
                    detail = str(block.get("detail") or "")
                    if str(block.get("tone") or "") == "error":
                        items.append({"kind": "error", "label": label,
                                      "message": detail or label})
                    else:
                        item = {"kind": "event", "label": label,
                                "detail": detail,
                                "icon": str(block.get("icon") or "activity"),
                                "tone": str(block.get("tone") or "info")}
                        if isinstance(block.get("payload"), dict):
                            item["payload"] = block["payload"]
                        items.append(item)
    else:
        reasoning = str(msg.get("reasoning") or "")
        if reasoning.strip():
            items.append({"kind": "reasoning", "text": reasoning,
                          "key": f"reason:{msg.get('id')}:0"})
        if text.strip():
            items.append({"kind": "assistant", "text": text,
                          "key": f"text:{msg.get('id')}:0"})
    # `name · model · N tools` is the attribution line, not a step status;
    # flagged so the fold still reads `Completed` for a history turn.
    items.append({"kind": "status", "label": " · ".join(b for b in bits if b),
                  "attribution": True})
    return items


def _transcript_entry(self, session_id: str, refresh: bool) -> dict[str, Any]:
    """Per-session paging state. ``refresh`` restarts it from the newest page."""
    with self._session_lock(session_id):
        entry = self._transcript_cache.get(session_id)
        if entry and not refresh:
            return entry
        entry = {"messages": [], "cursor": "", "done": False,
                 "limit": self._FETCH_PAGE, "error": None}
        self._transcript_cache[session_id] = entry
        # Start with the newest page. Export reads the entire session in a
        # single response and makes opening a large session wait on history
        # the user has not asked to see yet; older pages load on demand.
        self._fetch_older(session_id, entry)
        if not entry["messages"] and entry["error"] is not None:
            # Keep export as a recovery path for servers that cannot page
            # this session, rather than the normal open path.
            if self._load_export(session_id, entry):
                self._weave(session_id, entry)
                return entry
            entry["done"] = True
            self._transcript_cache.pop(session_id, None)
            raw = None
            if not self._configured_url:
                path = f"{self._SESSIONS_PATH}/{urllib.parse.quote(session_id, safe='')}/message"
                raw = self._cli_json(f"{path}?limit=1000&order=desc")
            rows = raw.get("data") if isinstance(raw, dict) else raw
            if not isinstance(rows, list) or not rows:
                raise RuntimeError(
                    f"OpenCode did not return the session transcript ({entry['error']})."
                ) from entry["error"]
            entry.update(messages=list(reversed(rows)), done=True, error=None)
            self._weave(session_id, entry)
            self._transcript_cache[session_id] = entry
        return entry


def _weave(self, session_id: str, entry: dict[str, Any]) -> None:
    """Interleave turns other agents (Copilot) ran in this session's
    Freeda conversation, so one transcript shows the whole conversation."""
    try:
        from freeda_app.runtime import code_backend

        conv = code_backend.conversation_for("opencode", session_id)
        woven = self.woven_messages(conv) if conv else []
        all_rows = self.woven_messages(conv, include_opencode=True) if conv else []
    except Exception as exc:
        print(f"[workspace] weave {session_id}: {exc}", flush=True)
        return
    if not woven:
        woven = []
    # OpenCode's native transcript is shown instead of a duplicate woven
    # user row. Copy saved prompt details onto that native row by exact
    # authored text so capture survives refresh and older-message paging.
    prompt_rows: dict[str, dict[str, Any]] = {}
    for row in all_rows:
        if row.get("type") == "woven" and row.get("role") == "user" and row.get("prompt_details"):
            prompt_rows[str(row.get("text") or "").strip()] = row["prompt_details"]
    merged: list[Any] = []
    native = [m for m in entry["messages"] if not (isinstance(m, dict) and m.get("type") == "woven")]
    for msg in native:
        if not isinstance(msg, dict) or str(msg.get("type") or "").lower() != "user":
            continue
        text = msg.get("text")
        if not isinstance(text, str) or not text.strip():
            meta = msg.get("metadata")
            text = meta.get("displayText") if isinstance(meta, dict) else ""
        detail = prompt_rows.get(str(text or "").strip())
        if detail:
            msg["prompt_details"] = detail
    j = 0
    last = 0.0
    for msg in native:
        stamp = self._created(msg) or last
        while j < len(woven) and self._created(woven[j]) <= stamp:
            merged.append(woven[j]); j += 1
        merged.append(msg)
        last = stamp
    merged.extend(woven[j:])
    entry["messages"] = merged


def woven_messages(cls, conv: str, *, include_opencode: bool = False,
                   rows_override: Optional[list[dict[str, Any]]] = None) -> list[dict[str, Any]]:
    """Conversation turns from the shared log as transcript records."""
    from freeda_app.runtime import code_backend

    out = []
    rows = list(enumerate(rows_override if rows_override is not None
                          else code_backend.read_turns(conv)))
    rows.sort(key=lambda pair: (float(pair[1].get("ts") or 0), pair[0]))
    for i, row in rows:
        if not include_opencode and row.get("backend") == "opencode":
            continue
        role = str(row.get("role") or "")
        common = {"id": f"woven:{conv}:{i}",
                  "time": {"created": int(float(row.get("ts") or 0) * 1000)}}
        if role == "compaction":
            out.append({**common, "type": "compaction", "status": "completed",
                        "summary": str(row.get("content") or ""),
                        "reason": "OpenCode compacted context",
                        "model": {"id": str(row.get("model") or "")}})
        elif role == "compaction_error":
            out.append({**common, "type": "compaction", "status": "failed",
                        "error": str(row.get("content") or "Context compaction failed")})
        else:
            out.append({**common, "type": "woven", "role": role,
                        "backend": str(row.get("backend") or "freeda"),
                        "text": str(row.get("content") or ""),
                        "tools": list(row.get("tools") or []),
                        "blocks": list(row.get("blocks") or []),
                        "reasoning": str(row.get("reasoning") or ""),
                        "model": str(row.get("model") or ""),
                        "prompt_details": row.get("prompt_details") or {}})
    return out


def native_rows(messages: list[Any]) -> list[dict[str, Any]]:
    """User/assistant text of an OpenCode session, for the shared log.

    Consecutive assistant steps of one run are joined into one reply.
    """
    rows: list[dict[str, Any]] = []
    for msg in messages:
        if not isinstance(msg, dict):
            continue
        mtype = str(msg.get("type") or "")
        ts = _facade()._OpenCodeProjectService._created(msg)
        if mtype == "user":
            text = msg.get("text")
            if not isinstance(text, str) or not text.strip():
                meta = msg.get("metadata")
                text = meta.get("displayText") if isinstance(meta, dict) else ""
            if isinstance(text, str) and text.strip():
                rows.append({"role": "user", "content": text.strip(), "ts": ts})
        elif mtype == "assistant":
            parts = [str(p.get("text") or "") for p in msg.get("content") or []
                     if isinstance(p, dict) and p.get("type") == "text"]
            text = "\n\n".join(t.strip() for t in parts if t.strip())
            if not text:
                continue
            model = msg.get("model")
            model_id = str(model.get("id") or "") if isinstance(model, dict) else ""
            if rows and rows[-1]["role"] == "assistant":
                rows[-1]["content"] += "\n\n" + text
                rows[-1]["ts"] = ts or rows[-1]["ts"]
            else:
                rows.append({"role": "assistant", "content": text, "ts": ts,
                             "model": model_id})
    return rows


def _push_unique(items: list[dict[str, Any]], item: dict[str, Any]) -> None:
    """Append ``item`` unless it repeats the error/notice just before it.

    OpenCode records a failure on the assistant step *and* on the idle
    marker that ends the run; showing both would double every error.
    """
    for prev in reversed(items[-3:]):
        if prev.get("kind") not in ("error", "notice", "status"):
            break
        if prev.get("kind") == item.get("kind") and (
            (item["kind"] == "error" and prev.get("message") == item.get("message"))
            or (item["kind"] == "notice" and prev.get("label") == item.get("label"))
        ):
            return
    items.append(item)


def _model_summary(info: Any, messages: list[Any]) -> dict[str, Any]:
    """The session's selected model (used for the next turn) and the model
    the most recent step actually ran on."""
    info = info if isinstance(info, dict) else {}
    last: dict[str, str] = {}
    selected = _facade()._oc_model(info.get("model"))
    for msg in reversed(messages):
        if not isinstance(msg, dict):
            continue
        mtype = str(msg.get("type") or "")
        if not last and mtype == "assistant":
            last = _facade()._oc_model(msg.get("model"))
        if not selected and mtype == "model-switched":
            selected = _facade()._oc_model(msg.get("model"))
        if not selected and mtype == "user" and isinstance(msg.get("metadata"), dict):
            selected = _facade()._oc_model(msg["metadata"].get("model"))
        if last and selected:
            break
    return {"selected": selected or last, "last": last,
            "agent": str(info.get("agent") or "")}


def _assistant_status(msg: dict[str, Any]) -> str:
    model = msg.get("model")
    model_id = model.get("id") if isinstance(model, dict) else ""
    finish = str(msg.get("finish") or "").strip()
    if finish.lower() in {"success", "succeeded", "completed"}:
        finish = ""
    tokens = msg.get("tokens") if isinstance(msg.get("tokens"), dict) else {}
    bits = [b for b in ("OpenCode", model_id, finish) if b]
    try:
        out = int(tokens.get("output") or 0)
        if out:
            bits.append(f"{out} tok")
    except (TypeError, ValueError):
        pass
    return " · ".join(bits)

