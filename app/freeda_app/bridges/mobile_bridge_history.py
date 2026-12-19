"""Turn journal merging for the mobile bridge.

Extracted from ``mobile_bridge`` — folding live-turn snapshots, recovery
rows and metrics into the chat history rows the phone renders."""
from __future__ import annotations

import asyncio
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _mb():
    """The mobile_bridge facade, lazily — module state and cross-leaf names
    resolve through it, so monkeypatching the facade keeps working."""
    import sys as _sys
    return _sys.modules.get("freeda_app.bridges.mobile_bridge") or _sys.modules.get("mobile_bridge") or __import__("freeda_app.bridges.mobile_bridge", fromlist=["x"])

def _history_timestamp(value) -> float:
    try:
        return float(value or 0)
    except (TypeError, ValueError):
        return 0.0


def _history_turn(row: dict, mode: str) -> dict:
    """The fold/meta a finished code turn keeps, rebuilt from its log row.

    ``code_backend.append_turn`` already stores the tool calls, the streamed
    blocks, the model and the timestamp, so history can show the same
    ``Done · N events · Freeda {device}`` fold and the metadata row a live
    turn showed. Older rows simply carry fewer fields; the fold still renders.
    """
    events = []
    blocks: list = []
    for block in row.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("type") or "")
        text = str(block.get("text") or "").strip()
        if kind == "reasoning" and text:
            blocks.append({"kind": "reasoning", "text": text})
        elif kind == "narration" and text:
            blocks.append({"kind": "narration", "text": text})
        elif kind == "text" and text:
            blocks.append({"kind": "text", "text": text})
        elif kind == "tool":
            name = str(block.get("name") or "tool")
            result = block.get("result")
            result = result if isinstance(result, str) else ""
            events.append({"type": "tool_start", "data": {"name": name}})
            events.append({"type": "tool_end",
                           "data": {"name": name, "result": result[:240]}})
            blocks.append({"kind": "tool", "name": name, "args": block.get("args"),
                           "result": result[:240], "error": bool(block.get("error"))})
        elif kind in {"event", "notice", "route", "brain_switch"}:
            blocks.append({"kind": kind, "name": str(block.get("label") or kind),
                           "text": str(block.get("detail") or ""),
                           "data": block.get("payload") if isinstance(block.get("payload"), dict) else {},
                           "error": str(block.get("tone") or "") == "error"})
    # The final answer already appears in the reply bubble/area. Only drop a
    # trailing text block when it actually IS that answer; a trailing narration
    # part must stay in the fold (narration-retention plan, decision 0136).
    answer = str(row.get("content") or "").strip()
    for i in range(len(blocks) - 1, -1, -1):
        if blocks[i].get("kind") == "text":
            text = str(blocks[i].get("text") or "").strip()
            if not answer or text == answer:
                del blocks[i]
            break
    turn: dict = {"mode": str(mode)}
    if events:
        turn["events"] = events
    if blocks:
        turn["blocks"] = blocks
    if str(row.get("reasoning") or "").strip():
        turn["reasoning"] = str(row["reasoning"]).strip()
    if row.get("tools"):
        turn["tools"] = [str(t) for t in row["tools"]]
    if row.get("model"):
        turn["model"] = str(row["model"])
    if row.get("backend"):
        turn["backend"] = str(row["backend"])
    if _history_timestamp(row.get("ts")):
        turn["ts"] = _history_timestamp(row["ts"])
    meta = row.get("_mobile_turn_meta")
    if isinstance(meta, dict):
        turn["response_at"] = float(meta.get("response_at") or row.get("ts") or 0)
        turn["tps"] = float(meta.get("tps") or 0)
        turn["tps_estimated"] = bool(meta.get("tps_estimated"))
    if row.get("status"):
        turn["status"] = str(row.get("status"))
    if row.get("error"):
        turn["error"] = str(row.get("error"))
        turn.setdefault("status", "error")
    return turn


def _turn_prompt_key(text: str) -> str:
    """Normalize a journal prompt and transcript prompt for exact turn pairing."""
    try:
        from freeda_core import inject
        authored = inject.request(str(text or ""))
    except Exception:  # noqa: BLE001 - transcript should still load without optional parsing
        authored = str(text or "")
    try:
        authored, _files = _mb().attachments.split(authored)
    except Exception:  # noqa: BLE001 - malformed legacy attachment markup
        pass
    return " ".join(str(authored or "").split()).casefold()


def _merge_journal_turn(turn: dict, snapshot: dict) -> dict:
    """Backfill the ordered live journal timeline into a transcript turn."""
    if not isinstance(snapshot, dict):
        return turn
    # Keep the journal's durable identity and recovery state on history turns.
    # Mobile recovery actions must address this id; a UI-generated history id
    # cannot be matched against the saved live-turn record.
    if snapshot.get("id"):
        turn["id"] = str(snapshot["id"])
    if snapshot.get("session"):
        turn["session"] = str(snapshot["session"])
    recovery = snapshot.get("recovery")
    if not isinstance(recovery, dict) and str(snapshot.get("status") or "") == "error":
        try:
            from freeda_app.runtime import turn_recovery
            if turn_recovery.enabled():
                recovery = turn_recovery.classify_failure(
                    snapshot.get("error"), str(snapshot.get("mode") or turn.get("mode") or "chat"))
        except Exception:  # noqa: BLE001 - recovery guidance must not hide history
            recovery = None
    if isinstance(recovery, dict):
        turn["recovery"] = dict(recovery)
    blocks = []
    for block in snapshot.get("blocks") or []:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("kind") or "")
        if kind not in {"reasoning", "text", "narration", "tool", "notice", "route", "brain_switch", "event"}:
            continue
        blocks.append({key: block[key] for key in
                       ("kind", "text", "name", "args", "result", "error", "data")
                       if key in block})
    # A completed final answer already appears as formatted page text after the
    # fold; keep earlier narration here without duplicating that response. Only
    # drop the trailing text block when it actually equals the answer -- a
    # trailing narration part must stay in the fold (decision 0136).
    if str(snapshot.get("status") or "complete") == "complete":
        answer = str(snapshot.get("reply") or "").strip()
        for index in range(len(blocks) - 1, -1, -1):
            if blocks[index].get("kind") == "text":
                text = str(blocks[index].get("text") or "").strip()
                if not answer or text == answer:
                    del blocks[index]
                break
    else:
        # Text emitted before a failed/stopped turn ended is narration, not a
        # completed answer. Keep it in the activity fold after a restart.
        blocks = [dict(block, kind="narration") if block.get("kind") == "text" else block
                  for block in blocks]
    if blocks:
        turn["blocks"] = blocks
    events = snapshot.get("events")
    if isinstance(events, list) and events:
        turn["events"] = events
    turn["status"] = str(snapshot.get("status") or "complete")
    turn["started_at"] = snapshot.get("started_at")
    turn["finished_at"] = snapshot.get("finished_at")
    turn["reasoning"] = snapshot.get("reasoning") or turn.get("reasoning") or ""
    if snapshot.get("error"):
        turn["error"] = str(snapshot["error"])
    return turn


def _refresh_turn_recovery(snapshot: dict, session: str | None = None) -> dict:
    """Return a current turn snapshot with recovery actions reconciled to work state.

    The result of ``check_status`` is a point-in-time observation. Live and
    history refreshes must repeat that observation instead of reverting to the
    failure-time ``cleanup=unknown`` metadata saved in the journal.
    """
    if not isinstance(snapshot, dict) or not snapshot.get("id"):
        return snapshot if isinstance(snapshot, dict) else {}
    try:
        from freeda_app.runtime import turn_recovery
        if not turn_recovery.enabled():
            return snapshot
        if str(snapshot.get("status") or "") not in {"error", "stopped"}:
            return snapshot
        from freeda_app.runtime import live_turn
        stopped, current = live_turn.work_stopped(None, session or snapshot.get("session"))
        same_saved_turn = str(current.get("id") or "") == str(snapshot.get("id") or "")
        if same_saved_turn:
            snapshot = current
        else:
            # A newer saved turn superseded this one. Keep the old failure
            # readable, but do not carry forward a stale stopped confirmation.
            stopped = False
        if str(snapshot.get("status") or "") != "error":
            return snapshot
        recovery = snapshot.get("recovery")
        if not isinstance(recovery, dict):
            recovery = turn_recovery.classify_failure(
                snapshot.get("error"), str(snapshot.get("mode") or "chat"))
        # A confirmed stop is terminal for this saved turn. Keep it stable
        # across refreshes, even if a transient work-state read is incomplete.
        # A different current turn still clears the old confirmation above.
        previously_confirmed = (same_saved_turn and
                                recovery.get("cleanup") == "confirmed_stopped")
        snapshot["recovery"] = turn_recovery.after_status(
            recovery,
            stopped=bool(stopped) or previously_confirmed,
            # `stopped` describes this saved turn. A separate session becoming
            # active must not erase that confirmation during the next poll;
            # recovery starters still enforce the global busy gate below.
            active=str(snapshot.get("status") or "") == "active",
        )
    except Exception:  # noqa: BLE001 - recovery metadata must not break history/live reads
        pass
    return snapshot


def _backfill_journal_turns(rows: list[dict], mode: str, session: str) -> None:
    """Join saved timelines to replies and restore failed turns missing a reply row."""
    if not session:
        return
    try:
        from freeda_app.runtime import live_turn
        snapshots = live_turn.session_history(None, session)
    except Exception:  # noqa: BLE001 - a missing journal must not hide chat history
        return
    by_prompt: dict[str, list[dict]] = {}
    for snapshot in snapshots:
        key = _turn_prompt_key(str(snapshot.get("prompt") or ""))
        if key:
            by_prompt.setdefault(key, []).append(snapshot)
    source = list(rows)
    rebuilt: list[dict] = []
    for index, row in enumerate(source):
        rebuilt.append(row)
        if row.get("role") != "user":
            continue
        key = _turn_prompt_key(str(row.get("text") or ""))
        matches = by_prompt.get(key) or []
        if not matches:
            continue
        snapshot = matches.pop(0)
        if _history_timestamp(row.get("_ts") or row.get("ts")) <= 0:
            row["_ts"] = _history_timestamp(snapshot.get("started_at"))
        next_user = next((pos for pos in range(index + 1, len(source))
                          if source[pos].get("role") == "user"), len(source))
        assistant_row = next((source[pos] for pos in range(index + 1, next_user)
                              if source[pos].get("role") == "assistant"), None)
        if assistant_row is not None:
            if _history_timestamp(assistant_row.get("_ts") or assistant_row.get("ts")) <= 0:
                assistant_row["_ts"] = _history_timestamp(snapshot.get("finished_at"))
            assistant_row["turn"] = _merge_journal_turn(
                assistant_row.get("turn") or _history_turn({}, mode), snapshot)
        elif str(snapshot.get("status") or "active") in {"error", "stopped"}:
            # The user prompt is already in the transcript; synthesize only its
            # missing Freeda turn from the durable journal, never resend it.
            restored = _merge_journal_turn(_history_turn({}, mode), snapshot)
            rebuilt.append({"role": "assistant", "text": "", "turn": restored,
                            "_recovered_from_journal": True})
    # Some clients rewind a prompt after a failed provider call. The live-turn
    # journal still has the exact request, and prompt_store may have its
    # system/injection disclosure, so restore that pair instead of losing the
    # entire turn after the app restarts.
    try:
        from freeda_app.runtime import prompt_store
        captured = prompt_store.load(session)
    except Exception:
        captured = {}
    existing = [_turn_prompt_key(str(row.get("text") or ""))
                for row in rebuilt if row.get("role") == "user"]
    for matches in by_prompt.values():
        for snapshot in matches:
            status = str(snapshot.get("status") or "")
            if status not in {"error", "stopped"}:
                continue
            prompt = str(snapshot.get("prompt") or "").strip()
            key = _turn_prompt_key(prompt)
            if not key or key in existing:
                continue
            turn_id = str(snapshot.get("id") or "")
            detail = captured.get(f"turn:{turn_id}")
            if not detail:
                try:
                    from freeda_app.runtime import prompt_store
                    detail = prompt_store.backfill_legacy(session, f"turn:{turn_id}", prompt)
                except Exception:
                    detail = None
            user = {"role": "user", "text": _mb()._inject.request(prompt),
                    "_ts": snapshot.get("started_at") or 0}
            if isinstance(detail, dict):
                user["prompt_details"] = detail
            rebuilt.append(user)
            rebuilt.append({"role": "assistant", "text": "",
                            "turn": _merge_journal_turn(_history_turn({}, mode), snapshot),
                            "_recovered_from_journal": True})
            existing.append(key)
    # A failed turn may be missing from the canonical transcript entirely. Its
    # prompt and recovery fold above are reconstructed from the journal, so put
    # them back at their recorded time instead of making old failures look like
    # new turns at the end of mobile history. The improved workspace applies
    # this same chronological insertion when it restores missing prompts.
    def history_order(item: dict) -> float:
        stamp = item.get("_ts") or item.get("ts")
        turn = item.get("turn") if isinstance(item.get("turn"), dict) else {}
        if not stamp:
            stamp = (turn.get("finished_at") or turn.get("response_at")
                     or turn.get("ts") or turn.get("started_at"))
        value = _history_timestamp(stamp)
        return value if value > 0 else float("inf")

    rows[:] = [row for _stamp, _index, row in sorted(
        ((history_order(row), index, row) for index, row in enumerate(rebuilt)),
        key=lambda item: (item[0], item[1]))]


def _attach_mobile_turn_metrics(rows: list[dict], mode: str, session: str = "") -> None:
    """Attach saved throughput and response times to matching mobile history turns."""
    try:
        from freeda_app.runtime import live_turn
        from freeda_app.runtime import usage_metrics

        sid = str(session or "")
        if sid.startswith(("conv:", "chat:")):
            sid = sid.split(":", 1)[1]
        sid = sid or live_turn.session_for(mode, _mb().client)
        metrics = [item for item in usage_metrics.turns()
                   if str(item.get("sid") or "") == str(sid or "")]
    except Exception:  # noqa: BLE001 - a missing metrics ledger must not hide history
        metrics = []
    used: set[int] = set()
    previous_user_at = 0.0
    for row in rows:
        if row.get("role") == "user":
            previous_user_at = _history_timestamp(row.get("_ts") or row.get("ts"))
            continue
        if row.get("role") != "assistant":
            continue
        response_at = _history_timestamp(row.get("_ts") or row.get("ts"))
        if not response_at:
            continue
        matches = sorted((abs(float(item.get("ts") or 0) - response_at), i, item)
                         for i, item in enumerate(metrics) if i not in used)
        metric = {}
        if matches and matches[0][0] < 3600:
            _, index, metric = matches[0]
            used.add(index)
        tps = float(metric.get("tps") or 0)
        estimated = False
        if tps <= 0 and previous_user_at > 0 and response_at > previous_user_at:
            try:
                from freeda_app.runtime import context_utils

                output_tokens = context_utils.estimate_tokens(row.get("text") or "")
                tps = context_utils.tokens_per_second(output_tokens, response_at - previous_user_at)
                estimated = tps > 0
            except Exception:  # noqa: BLE001 - throughput is optional presentation metadata
                pass
        row["_mobile_turn_meta"] = {
            "response_at": response_at,
            "tps": tps,
            "tps_estimated": bool(metric.get("est")) or estimated,
            "model": "/".join(str(metric.get(key) or "") for key in ("prov", "model")
                               if metric.get(key)),
        }



