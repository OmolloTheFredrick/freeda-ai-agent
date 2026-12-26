"""Reading side of live turns: journals, folds, history and recovery.

Extracted from ``live_turn`` — the on-disk journal layout, fold construction,
session history and the crash-recovery scan. The turn-state helpers they need
(``_locked``, ``_apply_ops`` …) are reached back in ``live_turn``; the facade
re-exports these names lazily (PEP 562) so neither import order can circularly
break.
"""
from __future__ import annotations

import json
import os
import time
from pathlib import Path
from typing import Any, Optional

import pickle
import re
import threading

from freeda_core.access import principal_key
from freeda_app.runtime.live_turn import (
    PHASE_LABELS,
    _apply_ops,
    _locked,
    _persist_finish,
    _reconcile,
)

def _base_path() -> Path:
    return Path(os.environ.get("FREEDA_LIVE_TURN_FILE") or
                (Path.home() / ".freeda" / "live_turn.json"))


def _live_dir() -> Path:
    """Root of the per-session journals (an env override for tests)."""
    env = os.environ.get("FREEDA_LIVE_DIR")
    if env:
        return Path(env)
    # Keep journals beside the legacy snapshot by default.
    return _base_path().parent / "live"


def _safe_key(key: str) -> str:
    """A filename-safe principal key (ids are config-provided, not trusted)."""
    cleaned = re.sub(r"[^A-Za-z0-9_.-]", "_", str(key or "")).strip("._")
    return cleaned or "principal"


def _journal_dir(principal: Any = None) -> Path:
    return _live_dir() / _safe_key(principal_key(principal))


def _journal_path(principal: Any, session: Any) -> Path:
    return _journal_dir(principal) / f"{_safe_key(str(session))}.jsonl"


def _read_journal(path: Path) -> list[dict[str, Any]]:
    try:
        raw = path.read_text(encoding="utf-8")
    except OSError:
        return []
    out: list[dict[str, Any]] = []
    for line in raw.splitlines():
        line = line.strip()
        if not line:
            continue
        try:
            record = json.loads(line)
        except ValueError:
            continue
        if isinstance(record, dict):
            out.append(record)
    return out


def _append_records(path: Path, records: list[dict[str, Any]]) -> None:
    """Append ``records`` to a journal under its lock, numbering each with the
    next ``seq`` (read from the file, so two processes stay monotonic)."""
    if not records:
        return
    try:
        with _locked(path):
            seq = 0
            for line in reversed(path.read_text(encoding="utf-8").splitlines()
                                 if path.exists() else []):
                line = line.strip()
                if not line:
                    continue
                try:
                    seq = int(json.loads(line).get("seq") or 0)
                except ValueError:
                    seq = 0
                break
            rows = []
            for record in records:
                seq += 1
                rows.append(json.dumps({**record, "seq": seq},
                                       ensure_ascii=False, separators=(",", ":")))
            path.parent.mkdir(parents=True, exist_ok=True)
            with path.open("a", encoding="utf-8") as handle:
                handle.write("\n".join(rows) + "\n")
                handle.flush()
                os.fsync(handle.fileno())
    except OSError:
        return


def fold_step_count(blocks: list[Any]) -> int:
    """Thought-process steps a folded turn contains, for both surfaces.

    One rule everywhere (decision 0146): every non-tool block is a step, and
    the final answer text counts as one too even though a surface renders it in
    the response bubble. Empty reasoning/text/narration blocks are skipped.
    """
    count = 0
    for block in blocks or []:
        if not isinstance(block, dict):
            continue
        kind = str(block.get("kind") or "")
        if kind == "tool":
            continue
        if kind in ("reasoning", "text", "narration") and not str(block.get("text") or "").strip():
            continue
        count += 1
    return count


def _fold_journal(lines: list[dict[str, Any]], turn_id: Optional[str] = None) -> dict[str, Any]:
    """Fold a session journal's newest turn into the snapshot dict clients use."""
    start = None
    for i in range(len(lines) - 1, -1, -1):
        if (lines[i].get("type") == "turn"
                and (not turn_id or str(lines[i].get("id") or "") == str(turn_id))):
            start = i
            break
    if start is None:
        return {}
    head = lines[start]
    turn_id = str(head.get("id") or "")
    data: dict[str, Any] = {
        "id": head.get("id"), "session": head.get("session"),
        "source": head.get("source"), "origin": head.get("origin"),
        "owner": head.get("owner"), "mode": head.get("mode"),
        "prompt": head.get("prompt"), "status": "active",
        "started_at": head.get("started_at"), "driver_pid": head.get("driver_pid"),
        "text": "", "stream": "", "reasoning": "", "events": [], "blocks": [],
        "phase": "thinking",
        "activity": {"phase": "thinking", "label": PHASE_LABELS["thinking"], "detail": ""},
    }
    ops: list[tuple[str, Any]] = []
    # Recovery status is a post-finish observation. A delayed duplicate finish
    # record can arrive after it (for example, when the owner and bridge both
    # reconcile the same terminal turn); never let that older failure-time
    # metadata erase a newer status check.
    latest_recovery_status: dict[str, Any] | None = None
    last_seq = int(head.get("seq") or 0)
    last_at = head.get("at") or head.get("started_at")
    for line in lines[start + 1:]:
        # One journal file holds every turn of a conversation, in the order their
        # records land: a stale-turn reconcile can append a ``finish`` for an old
        # turn while this one is still streaming. Applying that record to the turn
        # being folded marked a running turn finished (and hid its reply), so a
        # record that names a different turn is ignored here.
        owner = line.get("turn")
        if owner and turn_id and str(owner) != turn_id:
            continue
        kind = str(line.get("type") or "")
        # History folds scan past the entire journal so a delayed finish can
        # attach to its original turn. A later turn header is not an event.
        if kind == "turn":
            continue
        last_seq = max(last_seq, int(line.get("seq") or 0))
        last_at = line.get("at") or last_at
        payload = line.get("data") if isinstance(line.get("data"), dict) else {}
        if kind == "finish":
            data["status"] = line.get("status") or "complete"
            if line.get("reply"):
                data["reply"] = line["reply"]
            if line.get("error"):
                data["error"] = line["error"]
            if line.get("note"):
                data["note"] = line["note"]
            if isinstance(line.get("recovery"), dict):
                data["recovery"] = line["recovery"]
            if isinstance(line.get("cleanup_ack"), dict) and isinstance(data.get("recovery"), dict):
                data["recovery"]["cleanup_ack"] = line["cleanup_ack"]
            data["finished_at"] = line.get("finished_at")
        elif kind == "recovery_status":
            recovery = payload.get("recovery")
            if isinstance(recovery, dict):
                latest_recovery_status = recovery
        elif kind == "claim":
            # A takeover record ("Work from here"): ownership only decides where
            # approval cards show, so fold it into the snapshot rather than
            # treating it as a progress event.
            if line.get("owner"):
                data["owner"] = str(line["owner"])
            if line.get("taken_over_at"):
                data["taken_over_at"] = line["taken_over_at"]
        elif kind in ("text", "reasoning"):
            chunk = str(payload.get("text") or "")
            data[kind] = (data[kind] + chunk)[-(100_000 if kind == "text" else 40_000):]
            ops.append((kind, chunk))
        elif kind:
            data["events"].append({"type": kind, "data": payload, "at": line.get("at")})
            ops.append((kind, payload))
    data["seq"] = last_seq
    data["updated_at"] = last_at
    if latest_recovery_status is not None:
        data["recovery"] = latest_recovery_status
    data["events"] = data["events"][-500:]
    _apply_ops(data, ops)
    # The end wins over the last progress record: a finished turn reads
    # "Completed" (or the failure), never the tool it happened to stop after.
    if str(data.get("status")) != "active":
        data["phase"] = data["status"]
        data["activity"] = {
            "phase": data["status"],
            "label": PHASE_LABELS.get(data["status"], str(data["status"]).title()),
            "detail": str(data.get("error") or "")[:120],
            "at": data.get("finished_at") or time.time(),
        }
    # `text` is every text part joined; `stream` is the latest narration part --
    # the last text block even after a tool or thought follows it -- so a surface
    # keeps showing it and replaces it only when the next part arrives. Using the
    # *trailing* block blanked the tail the moment a tool started (a flash).
    blocks = data.get("blocks") or []
    for block in reversed(blocks):
        if block.get("kind") == "text":
            data["stream"] = str(block.get("text") or "")
            break
    # One canonical step count for every surface (decision 0146): the fold's
    # non-tool blocks, including the answer text. Desktop and phone both read
    # this so a finished turn shows the same number everywhere.
    data["step_count"] = fold_step_count(blocks)
    return data


def _split_turns(lines: list[dict[str, Any]]) -> list[list[dict[str, Any]]]:
    """Split a journal's raw lines into one slice per turn, oldest first."""
    starts = [i for i, line in enumerate(lines) if line.get("type") == "turn"]
    return [lines[start:(starts[pos + 1] if pos + 1 < len(starts) else len(lines))]
            for pos, start in enumerate(starts)]


_FOLD_CACHE: dict[tuple[str, str], tuple[tuple[int, int], bytes]] = {}
_FOLD_CACHE_LOCK = threading.Lock()


def _cached_fold(kind: str, journal: Path, compute) -> list[dict[str, Any]]:
    """Fold ``journal`` once per (mtime, size) and hand each caller a copy.

    History reads fold the same append-only journal several times per request
    (tens of MB on long sessions), which held the GIL for seconds and starved
    the mobile bridge. ``compute`` returns ``(result, settled)``; a result is
    kept only when settled (every turn ended -- an active turn's state depends
    on its driver's liveness, not on the file) and the file did not change
    while it was folded.
    """
    def stamp() -> tuple[int, int] | None:
        try:
            st = journal.stat()
        except OSError:
            return None
        return (st.st_mtime_ns, st.st_size)

    key = (kind, str(journal))
    before = stamp()
    with _FOLD_CACHE_LOCK:
        hit = _FOLD_CACHE.get(key)
    if hit and before and hit[0] == before:
        return pickle.loads(hit[1])
    result, settled = compute()
    if settled and before and stamp() == before:
        with _FOLD_CACHE_LOCK:
            _FOLD_CACHE[key] = (before, pickle.dumps(result, pickle.HIGHEST_PROTOCOL))
    return result


def session_history(principal: Any = None, session: Any = None) -> list[dict[str, Any]]:
    """Return every journalled turn for one session, oldest first.

    Unlike :func:`snapshot`, this folds each turn against the full append-only
    journal. That matters when a delayed finish record was written after a later
    turn began: it still belongs to the older turn and must remain in history.
    An active turn is reconciled only when its driver process is confirmed gone,
    so history readers can restore it after a crash or restart.
    """
    session = str(session or "").strip()
    if not session:
        return []
    journal = _journal_path(principal, session)
    return _cached_fold("history", journal, lambda: _session_history(journal))


def _session_history(journal: Path) -> tuple[list[dict[str, Any]], bool]:
    lines = _read_journal(journal)
    starts = [i for i, line in enumerate(lines) if line.get("type") == "turn"]
    ended = {str(line.get("turn")) for line in lines
             if line.get("type") == "finish" and line.get("turn")}
    # Folding each turn against the whole journal is O(turns x lines) and took
    # seconds on long sessions. Bucket records by owning turn once, then fold
    # each turn over its own records plus any untagged ones -- exactly the
    # records _fold_journal would have applied.
    heads: dict[str, int] = {}
    owned: dict[str, list[int]] = {}
    untagged: list[int] = []
    for i, line in enumerate(lines):
        if line.get("type") == "turn" and line.get("id"):
            heads[str(line["id"])] = i
        owner = line.get("turn")
        if owner:
            owned.setdefault(str(owner), []).append(i)
        else:
            untagged.append(i)

    def _turn_lines(turn_id: str) -> list[dict[str, Any]]:
        head = heads[turn_id]
        rest = [i for i in owned.get(turn_id, ()) if i > head]
        if untagged:
            rest = sorted(rest + [i for i in untagged if i > head])
        return [lines[head]] + [lines[i] for i in rest]

    turns: list[dict[str, Any]] = []
    for start in starts:
        turn_id = str(lines[start].get("id") or "")
        if not turn_id:
            continue
        turn = _fold_journal(_turn_lines(turn_id), turn_id)
        if turn:
            turn = _reconcile(turn)
            if turn.get("stale") and turn_id not in ended:
                _persist_finish(journal, turn)
            turns.append(turn)
    return turns, all(str(t.get("status") or "") != "active" for t in turns)


def _block_from_journal(block: dict[str, Any]) -> Optional[dict[str, Any]]:
    """One journal block as the canonical log's own block shape.

    The journal folds into ``kind`` (``text``/``reasoning``/``tool``/``notice``);
    the conversation log stores ``type`` and is what the workspace renders, so a
    recovered turn must be translated on the way back.
    """
    kind = str(block.get("kind") or "")
    if kind == "text":
        return {"type": "text", "text": str(block.get("text") or "")}
    if kind == "reasoning":
        return {"type": "reasoning", "text": str(block.get("text") or "")}
    if kind == "tool":
        name = str(block.get("name") or "tool")
        return {"type": "tool", "id": str(block.get("id") or ""), "name": name,
                "args": block.get("args") or {}, "result": block.get("result") or "",
                "status": "error" if block.get("error") else "completed",
                "error": bool(block.get("error"))}
    if kind:
        item = {"type": "event", "label": str(block.get("name") or kind),
                "detail": str(block.get("text") or ""), "icon": "activity",
                "tone": "info"}
        if isinstance(block.get("data"), dict):
            item["payload"] = block["data"]
        return item
    return None


def _last_text_block(blocks: list[Any]) -> str:
    """The newest text block's text, which is the turn's answer (not narration)."""
    for block in reversed(blocks):
        if isinstance(block, dict) and block.get("kind") == "text":
            text = str(block.get("text") or "").strip()
            if text:
                return text
    return ""


def turn_answer(turn: dict[str, Any]) -> str:
    """The user-facing answer for a journalled turn, never its narration.

    A *completed* turn's answer is its recorded ``reply``. An older journal may
    lack one, so its last text block stands in (OpenCode streams narration
    between tools and the final text is the answer). A turn that errored or was
    stopped has no answer at all: what streamed is narration, so it stays in
    ``blocks`` for the fold and must never fill the reply bubble. That was the
    repeated bug where a cut turn came back showing "Now I'll edit..." -- the
    last narration line -- as if it were Freeda's response.
    """
    answer = str(turn.get("reply") or "").strip()
    if answer:
        return answer
    if str(turn.get("status") or "complete") != "complete":
        return ""
    return _last_text_block(turn.get("blocks") or []) or str(turn.get("text") or "").strip()


def _row_from_turn(turn: dict[str, Any], user_row: dict[str, Any]) -> dict[str, Any]:
    """A canonical-log assistant row rebuilt from one journalled turn."""
    blocks = [b for b in (_block_from_journal(x) for x in (turn.get("blocks") or [])
                          if isinstance(x, dict)) if b is not None]
    status = str(turn.get("status") or "complete")
    error = str(turn.get("error") or "").strip()
    if status != "complete":
        # Streamed text from a failed turn is narration, never a final answer.
        # Retain it in the activity fold so a restart does not erase the work
        # that led up to the failure.
        blocks = [dict(b, type="narration") if b.get("type") == "text" else b
                  for b in blocks]
        blocks.append({"type": "event",
                       "label": "Stopped" if status == "stopped" else "Failed",
                       "detail": error or f"the turn was {status}",
                       "icon": "alert-triangle" if status == "error" else "octagon",
                       "tone": "error" if status == "error" else "warn"})
    # Only a completed turn has an answer. A stopped or errored turn has its
    # narration removed above, so the failure (not the last "Now I'll..." line)
    # is what the transcript and the phone show.
    answer = turn_answer(turn)
    if not answer and status != "complete":
        answer = error or ("Turn stopped" if status == "stopped" else "The turn failed")
    row: dict[str, Any] = {
        "ts": float(turn.get("finished_at") or turn.get("updated_at")
                    or turn.get("started_at") or 0) or time.time(),
        "backend": str(user_row.get("backend") or "opencode"),
        "role": "assistant",
        "content": answer,
        "blocks": blocks,
        "recovered": True,
        "status": status,
    }
    if error:
        row["error"] = error
    reasoning = "\n\n".join(b["text"] for b in blocks if b.get("type") == "reasoning")
    if reasoning:
        row["reasoning"] = reasoning
    tools = [b["name"] for b in blocks if b.get("type") == "tool"]
    if tools:
        row["tools"] = tools
    return row


def _ended_segments(journal: Path) -> tuple[list[dict[str, Any]], bool]:
    """Every finished turn in ``journal``, folded per positional segment, and
    whether no turn was still active."""
    lines = _read_journal(journal)
    # A turn's ``finish`` is appended at the journal's tail (``_persist_finish``
    # writes there), but ``_split_turns`` groups records by position, so that
    # record never lands in the segment of the turn it names. Folding that turn
    # read ``active`` again, reconciled it stale, and appended another ``finish``
    # on every read -- 41 copies of one record by 2026-11-28. Record each end
    # once, however the records are ordered.
    ended = {str(line.get("turn")) for line in lines
             if line.get("type") == "finish" and line.get("turn")}
    folded: list[dict[str, Any]] = []
    settled = True
    for segment in _split_turns(lines):
        turn = _fold_journal(segment)
        if not turn or not turn.get("id"):
            continue
        end = _reconcile(turn)
        if end.get("status") == "active":
            settled = False
            continue
        if end.get("stale") and str(end.get("id")) not in ended:
            _persist_finish(journal, end)
        folded.append(end)
    return folded, settled


def recover_turns(principal: Any, session: Any,
                  rows: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Add the assistant row for any journalled turn the conversation log missed.

    A code turn writes its user row up front but its assistant row only when it
    succeeds, so a turn that errored, was stopped, or was cut by a restart leaves
    the prompt with nothing under it (incident 005). The session journal kept the
    turn's blocks, its reply and its end, so re-apply them to the log here: for
    every *finished* journalled turn whose segment has no assistant row, insert a
    synthetic one. In-flight turns (still ``active``) are skipped, and a turn
    whose driver has gone is reconciled first, so it reads ``stopped`` rather
    than vanishing. Pure with respect to ``rows``; the journal is the only file
    touched (a stale turn's end is recorded once, so every reader agrees).
    """
    session = str(session or "").strip()
    if not session or not rows:
        return list(rows)
    # Complete code conversations need no crash recovery. Avoid reading and
    # folding a potentially large append-only event journal on every session
    # open or history-page request; only consult it when a prompt has no saved
    # assistant result before the next prompt (or end of file).
    awaiting_reply = False
    needs_recovery = False
    for row in rows:
        role = str(row.get("role") or "")
        if role == "user":
            if awaiting_reply:
                needs_recovery = True
                break
            awaiting_reply = True
        elif role == "assistant" and awaiting_reply:
            content = str(row.get("content") or "").strip().lower()
            has_error_placeholder = bool(
                row.get("error") or str(row.get("status") or "").lower() in {"error", "failed", "stopped"}
                or content.startswith(("error:", "apierror:", "typeerror:"))
                or "request timed out" in content
                or "unexpected keyword argument" in content
            )
            if has_error_placeholder:
                needs_recovery = True
                break
            awaiting_reply = False
    if not needs_recovery and not awaiting_reply:
        return list(rows)
    journal = _journal_path(principal, session)
    folded = _cached_fold("recover", journal, lambda: _ended_segments(journal))
    if not folded:
        return list(rows)
    user_positions = [i for i, row in enumerate(rows)
                      if str(row.get("role") or "") == "user"]
    if not user_positions:
        return list(rows)
    inserts: dict[int, list[dict[str, Any]]] = {}
    misplaced_errors: set[int] = set()
    # Pair a folded turn with the user row that repeats its prompt. The journal
    # stores the prompt with the turn, and both files are append-only, so the
    # next unclaimed row carrying that text is the one the turn answers. Aligning
    # from the end of each list instead drifts whenever the counts differ -- the
    # newest turn is still running, or the log has a prompt the journal never saw
    # -- and attached a recovered answer to the next prompt, where it read as a
    # finished turn in the middle of the conversation.
    cursor = 0
    for turn in folded:
        prompt = " ".join(str(turn.get("prompt") or "").split())[:200]
        pos = None
        if prompt:
            for idx in range(cursor, len(user_positions)):
                row = rows[user_positions[idx]]
                if prompt in " ".join(str(row.get("content") or "").split()):
                    pos = user_positions[idx]
                    cursor = idx + 1
                    break
        else:
            # Older desktop OpenCode journals did not store the native user
            # prompt. Recover only when a single unanswered user row is a close
            # timestamp match; never attach progress to an arbitrary prompt.
            started = float(turn.get("started_at") or 0)
            candidates = []
            if started:
                for idx in range(cursor, len(user_positions)):
                    user_pos = user_positions[idx]
                    next_user = user_positions[idx + 1] if idx + 1 < len(user_positions) else len(rows)
                    if any(str(rows[j].get("role") or "") == "assistant"
                           for j in range(user_pos + 1, next_user)):
                        continue
                    try:
                        stamp = float(rows[user_pos].get("ts") or 0)
                    except (TypeError, ValueError):
                        stamp = 0
                    if stamp and abs(started - stamp) <= 900:
                        candidates.append((abs(started - stamp), idx, user_pos))
            candidates.sort()
            if candidates and (len(candidates) == 1 or candidates[1][0] - candidates[0][0] > 5):
                _, idx, pos = candidates[0]
                cursor = idx + 1
        if pos is None:
            continue        # no prompt match: never attach it to a stranger's turn
        seg_end = (user_positions[cursor] if cursor < len(user_positions)
                   else len(rows))
        assistant_pos = next((j for j in range(pos + 1, seg_end)
                              if str(rows[j].get("role") or "") == "assistant"), None)
        if assistant_pos is not None:
            # Mobile already backfills journal progress into an error row. The
            # desktop log can contain the error placeholder without activity;
            # replace that incomplete row with the same canonical recovered
            # timeline so both surfaces reopen identically.
            if str(turn.get("status") or "complete") != "complete":
                recovered = _row_from_turn(turn, rows[pos])
                existing = rows[assistant_pos]
                for key in ("content", "blocks", "reasoning", "tools", "error", "status", "recovered"):
                    existing.pop(key, None)
                    if key in recovered:
                        existing[key] = recovered[key]
            continue
        # Some older/error paths wrote the assistant error row before the user
        # prompt that caused it. Mobile history repairs this by ordering journal
        # rows by their turn timestamps; the desktop reads the canonical code log
        # directly, so without this repair its error fold could appear above the
        # prompt. Only move a row from the immediately preceding user segment
        # when its error identity or timestamp ties it to this journal turn.
        previous_user = max((user_pos for user_pos in user_positions
                             if user_pos < pos), default=-1)
        expected_error = str(turn.get("error") or "").strip().casefold()
        try:
            expected_at = float(turn.get("finished_at") or turn.get("started_at") or 0)
        except (TypeError, ValueError):
            expected_at = 0.0
        candidates: list[tuple[tuple[int, float], int]] = []
        for candidate_pos in range(previous_user + 1, pos):
            candidate = rows[candidate_pos]
            if str(candidate.get("role") or "") != "assistant":
                continue
            content = str(candidate.get("content") or "").strip().casefold()
            candidate_error = str(candidate.get("error") or "").strip().casefold()
            status = str(candidate.get("status") or "").strip().casefold()
            looks_like_error = bool(
                candidate_error or status in {"error", "failed", "stopped"}
                or content.startswith(("error:", "apierror:", "typeerror:"))
                or "request timed out" in content
                or "unexpected keyword argument" in content
            )
            if not looks_like_error:
                continue
            text = candidate_error or content.removeprefix("error:").strip()
            exact_error = bool(expected_error and text and
                               (expected_error in text or text in expected_error))
            try:
                candidate_at = float(candidate.get("ts") or 0)
            except (TypeError, ValueError):
                candidate_at = 0.0
            close_in_time = bool(expected_at and candidate_at and
                                 abs(expected_at - candidate_at) <= 900)
            if exact_error or close_in_time:
                score = (0 if exact_error else 1, abs(expected_at - candidate_at)
                         if candidate_at and expected_at else float("inf"))
                candidates.append((score, candidate_pos))
        if candidates:
            _score, misplaced_pos = min(candidates)
            misplaced_errors.add(misplaced_pos)
        inserts.setdefault(seg_end, []).append(_row_from_turn(turn, rows[pos]))
    if not inserts:
        return list(rows)
    out: list[dict[str, Any]] = []
    for i, row in enumerate(rows):
        if i not in misplaced_errors:
            out.append(row)
        out.extend(inserts.get(i + 1, ()))
    return out

