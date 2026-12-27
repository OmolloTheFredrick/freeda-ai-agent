"""Chat-restoration helpers for the improved workspace surface.

Extracted from ``workspace-improved`` — the journal/native-history merge logic
used when a project or chat session reopens. Pure data shaping over rows; the
facade keeps thin method delegates so override semantics on ``ImprovedApi``
(and the ``WorkspaceApi`` base) are unchanged.
"""
from __future__ import annotations

import json
import time
from pathlib import Path
from typing import Any

from freeda_app.surfaces.workspace import WorkspaceApi

def _merge_project_prompt_details(conv: str, rows: list[dict[str, Any]],
                                  native_items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Preserve prompt metadata recovered from OpenCode's native history."""
    from freeda_app.runtime import code_backend

    native_prompt_rows = [item for item in native_items
                          if isinstance(item, dict) and item.get("kind") == "user"
                          and isinstance(item.get("prompt_details"), dict)]
    claimed: set[int] = set()
    for row in rows:
        existing = row.get("prompt_details")
        placeholder = (isinstance(existing, dict)
                      and not str(existing.get("system_prompt") or "").strip()
                      and "not saved" in str(existing.get("system_note") or "").lower())
        if row.get("role") != "user" or (isinstance(existing, dict) and not placeholder):
            continue
        key = WorkspaceApi._history_text_key(row.get("content"))
        for pos, item in enumerate(native_prompt_rows):
            if pos in claimed:
                continue
            native_key = WorkspaceApi._history_text_key(item.get("text"))
            if key and (key == native_key or (len(key) >= 48 and key in native_key)
                        or (len(native_key) >= 48 and native_key in key)):
                detail = item["prompt_details"]
                row["prompt_details"] = detail
                claimed.add(pos)
                try:
                    code_backend.set_prompt_details(
                        conv, str(row.get("backend") or "opencode"),
                        str(row.get("content") or ""), detail)
                except Exception:
                    pass
                break
    return rows


def _restore_failed_chat_activity(data: dict[str, Any]) -> dict[str, Any]:
    """Restore failed chat prompts using the actual transcript journal key."""
    name = str(data.get("name") or "")
    session_key = Path(name).stem if name else ""
    if not session_key:
        return WorkspaceApi._restore_failed_chat_activity(data)
    original_id = data.get("id")
    data["id"] = session_key
    try:
        from freeda_app.runtime import live_turn
        from freeda_app.runtime import prompt_store
        snapshots = live_turn.session_history(None, session_key)
        items = data.get("items") if isinstance(data.get("items"), list) else []
        prompts = []
        for item in items:
            if item.get("kind") == "user":
                try:
                    from freeda_core import inject
                    prompts.append(inject.request(str(item.get("text") or "")).casefold().strip())
                except Exception:
                    prompts.append(str(item.get("text") or "").casefold().strip())
        stamps = [float(item.get("_ts") or 0) for item in items
                  if item.get("kind") == "user" and item.get("_ts")]
        if stamps:
            low, high = min(stamps) - 300, max(stamps) + 300
            candidates = [turn for turn in snapshots
                          if low <= float(turn.get("started_at") or 0) <= high]
        else:
            candidates = snapshots[-8:]
        for turn in candidates:
            if str(turn.get("status") or "") not in {"error", "stopped"}:
                continue
            raw_prompt = str(turn.get("prompt") or "").strip()
            try:
                from freeda_core import inject
                authored = inject.request(raw_prompt)
                key = inject.request(raw_prompt).casefold().strip()
            except Exception:
                authored = raw_prompt
                key = raw_prompt.casefold().strip()
            if not key or any(key == old or (len(key) >= 48 and key in old)
                              or (len(old) >= 48 and old in key) for old in prompts):
                continue
            detail = prompt_store.load(session_key).get(f"turn:{turn.get('id')}")
            if not detail:
                detail = prompt_store.backfill_legacy(
                    session_key, f"turn:{turn.get('id')}", raw_prompt)
            row = {"kind": "user", "text": authored,
                   "_ts": float(turn.get("started_at") or 0),
                   "prompt_details": detail}
            at = next((i for i, item in enumerate(items)
                       if float(item.get("_ts") or 0) > float(row["_ts"])), len(items))
            restored = WorkspaceApi._restore_failed_chat_activity(
                {"id": session_key, "items": [row]})
            items[at:at] = restored.get("items") or [row]
            prompts.append(key)
        data["items"] = items
        return data
    except Exception as exc:  # noqa: BLE001 - history remains viewable
        print(f"[workspace-improved] chat prompt recovery failed: {type(exc).__name__}", flush=True)
        return data
    finally:
        data["id"] = original_id


def _restore_missing_project_prompts(conv: str,
                                     rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Restore failed prompts that never reached the canonical code log.

    The turn journal begins before the backend saves its user row. If
    ``append_turn`` itself fails, the journal is the only durable copy of
    that prompt, and the standard recovery fold has no row to attach to.
    Add a display-only prompt row so the fold can restore its activity.
    """
    if not conv:
        return rows
    try:
        from freeda_app.runtime import live_turn

        snapshots = live_turn.session_history(None, conv)
    except Exception as exc:  # noqa: BLE001 - history remains readable
        print(f"[workspace-improved] prompt recovery {conv}: {exc}", flush=True)
        return rows

    user_positions = [i for i, row in enumerate(rows)
                      if str(row.get("role") or "") == "user"]
    claimed: set[int] = set()
    missing: list[dict[str, Any]] = []

    def matches(left: Any, right: Any) -> bool:
        a, b = WorkspaceApi._history_text_key(left), WorkspaceApi._history_text_key(right)
        if not a or not b:
            return False
        return a == b or (len(a) >= 48 and a in b) or (len(b) >= 48 and b in a)

    for snapshot in snapshots:
        if str(snapshot.get("status") or "") not in {"error", "stopped"}:
            continue
        prompt = str(snapshot.get("prompt") or "").strip()
        if not prompt:
            continue
        existing = next((pos for pos in user_positions if pos not in claimed
                         and matches(prompt, rows[pos].get("content"))), None)
        if existing is not None:
            claimed.add(existing)
            continue
        try:
            timestamp = float(snapshot.get("started_at") or snapshot.get("finished_at") or 0)
        except (TypeError, ValueError):
            timestamp = 0.0
        missing.append({"backend": "opencode", "role": "user", "content": prompt,
                        "ts": timestamp or time.time(), "recovered": True})

    if not missing:
        return rows
    restored = list(rows)
    for prompt_row in missing:
        at = float(prompt_row["ts"])
        index = next((i for i, row in enumerate(restored)
                      if float(row.get("ts") or 0) > at), len(restored))
        restored.insert(index, prompt_row)
    return restored


def _order_project_turns_from_journal(conv: str,
                                      rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Put failed code-turn activity after its journal-matched prompt.

    Legacy code logs can contain an assistant error placeholder whose row
    timestamp/order predates the user prompt. The mobile history reader
    orders journal-backed rows using turn start/finish times; the improved
    workspace previously passed the raw code-log order straight to the
    renderer. Use the journal as the authority for each matched failed turn,
    remove only a matching orphan placeholder before the prompt, then order
    the page chronologically with stable ties.
    """
    if not conv or not rows:
        return rows
    try:
        from freeda_app.runtime import live_turn

        snapshots = live_turn.session_history(None, conv)
    except Exception as exc:  # noqa: BLE001 - history remains viewable
        print(f"[workspace-improved] turn ordering unavailable: {type(exc).__name__}", flush=True)
        return rows
    if not snapshots:
        return rows

    ordered = list(rows)
    claimed_users: set[int] = set()
    remove: set[int] = set()
    insert_after: dict[int, list[dict[str, Any]]] = {}

    def prompt_matches(left: Any, right: Any) -> bool:
        a, b = WorkspaceApi._history_text_key(left), WorkspaceApi._history_text_key(right)
        return bool(a and b and (a == b or (len(a) >= 48 and a in b)
                                 or (len(b) >= 48 and b in a)))

    for snapshot in snapshots:
        prompt = str(snapshot.get("prompt") or "").strip()
        if not prompt:
            continue
        user_pos = next((i for i, row in enumerate(ordered)
                         if i not in claimed_users
                         and str(row.get("role") or "") == "user"
                         and prompt_matches(prompt, row.get("content"))), None)
        if user_pos is None:
            continue
        claimed_users.add(user_pos)
        user = ordered[user_pos]
        try:
            started_at = float(snapshot.get("started_at") or 0)
            finished_at = float(snapshot.get("finished_at") or
                                snapshot.get("updated_at") or started_at)
        except (TypeError, ValueError):
            started_at = finished_at = 0.0
        if started_at:
            user["ts"] = started_at

        next_user = next((i for i in range(user_pos + 1, len(ordered))
                          if str(ordered[i].get("role") or "") == "user"), len(ordered))
        assistant_pos = next((i for i in range(user_pos + 1, next_user)
                              if str(ordered[i].get("role") or "") == "assistant"), None)
        status = str(snapshot.get("status") or "complete")
        if status in {"error", "stopped"}:
            # A stale placeholder may sit immediately before the matched
            # user. Match its error text or close timestamp before removing
            # it; never sweep unrelated historical error rows.
            previous_user = max((i for i, row in enumerate(ordered[:user_pos])
                                 if str(row.get("role") or "") == "user"), default=-1)
            expected_error = str(snapshot.get("error") or "").strip().casefold()
            for i in range(previous_user + 1, user_pos):
                candidate = ordered[i]
                if i in remove or str(candidate.get("role") or "") != "assistant":
                    continue
                content = str(candidate.get("content") or "").strip().casefold()
                detail = str(candidate.get("error") or "").strip().casefold()
                is_error = bool(detail or str(candidate.get("status") or "").lower()
                                in {"error", "failed", "stopped"}
                                or content.startswith(("error:", "apierror:", "typeerror:"))
                                or "request timed out" in content
                                or "unexpected keyword argument" in content)
                if not is_error:
                    continue
                text = detail or content.removeprefix("error:").strip()
                exact = bool(expected_error and text and
                             (expected_error in text or text in expected_error))
                try:
                    candidate_at = float(candidate.get("ts") or 0)
                except (TypeError, ValueError):
                    candidate_at = 0.0
                close = bool(started_at and candidate_at
                             and abs(started_at - candidate_at) <= 900)
                if exact or close:
                    remove.add(i)

        if assistant_pos is not None:
            assistant = ordered[assistant_pos]
            if status in {"error", "stopped"} and finished_at:
                assistant["ts"] = finished_at
            continue
        if status not in {"error", "stopped"}:
            continue

        try:
            recovered = live_turn._row_from_turn(snapshot, user)
        except Exception:
            continue
        insert_after.setdefault(user_pos, []).append(recovered)

    if remove or insert_after:
        rebuilt: list[dict[str, Any]] = []
        for i, row in enumerate(ordered):
            if i not in remove:
                rebuilt.append(row)
            rebuilt.extend(insert_after.get(i, ()))
        ordered = rebuilt

    def sort_stamp(pair: tuple[int, dict[str, Any]]) -> tuple[float, int]:
        index, row = pair
        try:
            stamp = float(row.get("ts") or 0)
        except (TypeError, ValueError):
            stamp = 0.0
        return (stamp if stamp > 0 else float("inf"), index)

    return [row for _index, row in sorted(enumerate(ordered), key=sort_stamp)]
