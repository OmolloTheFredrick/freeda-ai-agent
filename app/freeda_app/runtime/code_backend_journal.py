"""The markdown turn journal and handoff notices for the code backends.

Extracted from ``code_backend`` via ``code_backend_sessions`` — appending and
reading the per-conversation JSONL journal, prompt details, pruning and the
oversized-session handoff text. Facade names resolve lazily through ``_cb()``.
"""
from __future__ import annotations

import json
import re
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Iterable, Optional

from freeda_core import inject


def _cb():
    import sys
    return sys.modules.get("freeda_app.runtime.code_backend") or __import__("freeda_app.runtime.code_backend", fromlist=["x"])

def _log_path(conv: Any) -> Path:
    safe = "".join(c if (c.isalnum() or c in "._-") else "_"
                   for c in _cb()._conversation_id(conv))
    return _cb().CONVERSATION_DIR / f"{safe}.jsonl"


def append_turn(conv: Any, backend: str, role: str, content: str,
                *, tools: Optional[list[str]] = None, model: str = "",
                ts: Optional[float] = None, reasoning: str = "",
                blocks: Optional[list[dict[str, Any]]] = None,
                prompt_details: Optional[dict[str, Any]] = None) -> int:
    """Append one message to the _cb().conversation's canonical log; return its index."""
    text = str(content or "").strip()
    if role == "user":
        # The canonical log is what the owner reads back and what a hand-off
        # replays; injected context belongs to one turn, never the record.
        text = inject.request(text)
    if not text:
        return 0
    with _cb()._sessions_lock:
        entry = _cb()._entry(conv)
        path = _log_path(conv)
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            record: dict[str, Any] = {
                "ts": float(ts) if ts else time.time(), "backend": backend,
                "role": role, "content": text,
            }
            if tools:
                record["tools"] = list(tools)
            if model:
                record["model"] = str(model)
            if str(reasoning or "").strip():
                record["reasoning"] = str(reasoning).strip()
            if blocks:
                record["blocks"] = blocks
            if role == "user" and isinstance(prompt_details, dict):
                record["prompt_details"] = {
                    "system_prompt": str(prompt_details.get("system_prompt") or ""),
                    "system_label": str(prompt_details.get("system_label") or "Effective system prompt"),
                    "system_note": str(prompt_details.get("system_note") or ""),
                    "injected_prompt": str(prompt_details.get("injected_prompt") or ""),
                    "injected_note": str(prompt_details.get("injected_note") or ""),
                    "native_recovery_checked": bool(prompt_details.get("native_recovery_checked")),
                }
            with path.open("a", encoding="utf-8") as fh:
                fh.write(json.dumps(record, ensure_ascii=False) + "\n")
        except OSError as exc:
            print(f"[code] could not append _cb().conversation log: {exc}", flush=True)
            return 0
        entry["turns"] = int(entry.get("turns") or 0) + 1
        _cb()._save_sessions(_cb()._load_sessions())
        return int(entry["turns"])


def read_turns(conv: Any) -> list[dict[str, Any]]:
    """Every message in the _cb().conversation's canonical log, oldest first."""
    rows: list[dict[str, Any]] = []
    try:
        text = _log_path(conv).read_text(encoding="utf-8", errors="replace")
    except OSError:
        return rows
    for line in text.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if isinstance(row, dict) and row.get("content"):
            if str(row.get("role") or "") == "user":
                # A turn written before injected blocks were stripped from the
                # record still carries them; hide that on every read.
                row = dict(row)
                row["content"] = inject.request(str(row["content"]))
                if not row["content"]:
                    continue
            rows.append(row)
    return rows


def set_prompt_details(conv: Any, backend: str, content: str,
                       details: dict[str, Any]) -> bool:
    """Attach captured prompt text to the newest matching user row."""
    path = _log_path(conv)
    with _cb()._sessions_lock:
        try:
            lines = path.read_text(encoding="utf-8", errors="replace").splitlines()
            rows = [json.loads(line) for line in lines if line.strip()]
            candidates = [i for i, row in enumerate(rows)
                          if row.get("role") == "user"
                          and row.get("backend") == backend
                          and row.get("content") == inject.request(str(content or "").strip())]
            target = candidates[-1] if candidates else None
            if target is None:
                return False
            rows[target]["prompt_details"] = {
                "system_prompt": str(details.get("system_prompt") or ""),
                "system_label": str(details.get("system_label") or "Effective system prompt"),
                "system_note": str(details.get("system_note") or ""),
                "injected_prompt": str(details.get("injected_prompt") or ""),
                "injected_note": str(details.get("injected_note") or ""),
                "native_recovery_checked": bool(details.get("native_recovery_checked")),
            }
            tmp = path.with_suffix(path.suffix + ".tmp")
            tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n" for row in rows), encoding="utf-8")
            tmp.replace(path)
            return True
        except (OSError, ValueError, TypeError):
            return False


def backfill_prompt_details(conv: Any, *, native_checked: bool = False) -> int:
    """Mark legacy user rows whose exact prompt provenance was not retained.

    Native provider prompts are recovered by the caller first. This pass makes
    the remaining historical gaps explicit and durable without inventing a
    system prompt or claiming that no context was injected.
    """
    path = _log_path(conv)
    changed = 0
    with _cb()._sessions_lock:
        try:
            rows = [json.loads(line) for line in
                    path.read_text(encoding="utf-8", errors="replace").splitlines()
                    if line.strip()]
            for row in rows:
                if row.get("role") != "user":
                    continue
                detail = row.get("prompt_details")
                if not isinstance(detail, dict):
                    detail = {
                        "system_prompt": "",
                        "system_label": "System prompt",
                        "system_note": "The effective system prompt was not saved for this earlier turn.",
                        "injected_prompt": "",
                        "injected_note": "No injection record was saved for this earlier turn.",
                    }
                    row["prompt_details"] = detail
                    changed += 1
                if native_checked and not detail.get("native_recovery_checked"):
                    detail["native_recovery_checked"] = True
                    changed += 1
            if changed:
                tmp = path.with_suffix(path.suffix + ".tmp")
                tmp.write_text("".join(json.dumps(row, ensure_ascii=False) + "\n"
                                                for row in rows), encoding="utf-8")
                tmp.replace(path)
        except (OSError, ValueError, TypeError):
            return 0
    return changed


def prune_turns(conv: Any, indices: Iterable[int], *,
                backup: bool = True) -> dict[str, Any]:
    """Remove raw log rows at 0-based ``indices`` and re-number the entry.

    The canonical log is the record the owner reads back and a hand-off replays,
    and a stray session's turns are unwanted history rather than messages the
    reader meant to send. Removal is destructive, so a timestamped ``.bak`` copy
    of the log is written first (unless ``backup=False``) and the registry's
    ``turns`` count is set to what remains. Returns
    ``{"removed", "kept", "backup"}``.
    """
    conv_id = _cb()._conversation_id(conv)
    path = _log_path(conv_id)
    drop = {int(index) for index in indices if int(index) >= 0}
    with _cb()._sessions_lock:
        try:
            text = path.read_text(encoding="utf-8", errors="replace")
        except OSError:
            return {"removed": 0, "kept": 0, "backup": ""}
        lines = text.splitlines()
        kept = [line for index, line in enumerate(lines) if index not in drop]
        removed = len(lines) - len(kept)
        backup_path = ""
        if removed and backup:
            stamp = time.strftime("%Y%m%d-%H%M%S", time.localtime())
            candidate = path.with_name(f"{path.name}.{stamp}.bak")
            try:
                candidate.write_text(text, encoding="utf-8")
                backup_path = str(candidate)
            except OSError:
                backup_path = ""
        if removed:
            try:
                path.write_text("\n".join(kept) + ("\n" if kept else ""),
                                encoding="utf-8")
            except OSError:
                return {"removed": 0, "kept": len(lines), "backup": backup_path}
            entry = _cb()._entry(conv_id)
            entry["turns"] = len(read_turns(conv_id))
            _cb()._save_sessions(_cb()._load_sessions())
        return {"removed": removed, "kept": len(kept), "backup": backup_path}


_HANDOFF_USER_CHARS = 1500
_HANDOFF_REPLY_CHARS = 1000


def handoff(conv: Any, backend: str, *, full: bool = False,
            max_chars: int = 6000) -> tuple[str, int, list[str]]:
    """Turns ``backend`` has not seen: ``(text, count, other backends)``.

    ``full`` replays the whole log, for when ``backend`` starts a fresh native
    session (first use, or its old session could not be resumed).
    """
    if full:
        rows = read_turns(conv)
        header = ("Here is this Freeda _cb().conversation so far (it may have run on "
                  "another agent or an earlier session); continue from it:")
    else:
        rows = _cb()._unseen(conv, backend)
        header = ("The user switched code agents. Here is the part of this same "
                  "Freeda _cb().conversation that happened on another agent:")
    if not rows:
        return "", 0, []
    origins = sorted({str(r.get("backend") or "freeda") for r in rows} - {backend})
    # Newest first, whole messages only: long replies are clipped so a few
    # walls of text can't crowd out the recent exchange.
    lines: list[str] = []
    used = 0
    for row in reversed(rows):
        role = str(row.get("role") or "")
        if role not in {"user", "assistant", "compaction"}:
            continue
        who = {"user": "User", "assistant": "Assistant",
               "compaction": "OpenCode context summary"}[role]
        origin = row.get("backend") or "freeda"
        body = str(row["content"]).strip()
        if who == "User":
            body = _cb().user_request(body)   # logs written before sync unwrapped prompts
            if not body:
                continue
        cap = _HANDOFF_USER_CHARS if who == "User" else _HANDOFF_REPLY_CHARS
        if len(body) > cap:
            body = body[:cap].rstrip() + " … [clipped]"
        line = f"[{who} · {origin}]\n{body}"
        if lines and used + len(line) > max_chars:
            lines.append("… earlier turns omitted …")
            break
        lines.append(line)
        used += len(line) + 2
    return f"{header}\n\n" + "\n\n".join(reversed(lines)), len(rows), origins


def handoff_text(conv: Any, backend: str, *, full: bool = False,
                 max_chars: int = 6000) -> str:
    return handoff(conv, backend, full=full, max_chars=max_chars)[0]


def handoff_notice(count: int, origins: list[str], full: bool) -> dict[str, str]:
    """The transcript chip shown when a backend is caught up on missed turns."""
    names = {"opencode": "OpenCode", "copilot": "Copilot", "codex": "Codex"}
    where = " and ".join(names.get(o, o.title()) for o in origins) or "earlier turns"
    label = f"Caught up from {where}" if origins or not full else "Restored _cb().conversation context"
    return {"tone": "info", "icon": "history", "label": label,
            "detail": f"{count} message{'s' if count != 1 else ''} replayed"}




