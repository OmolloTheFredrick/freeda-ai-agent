"""Small cross-process journal of Freeda's live chat turns.

The desktop, the phone bridge and the Telegram bridge have separate model
clients. This file lets any connected surface recover a turn's prompt and its
streamed progress after a socket or window reconnects.

Two views are kept:

* a **per-session journal**, ``~/.freeda/live/<principal>/<session>.jsonl`` --
  one line per mutation (``turn`` -> ``text``/``reasoning``/``tool_start``/... ->
  ``finish``), append-only and ``seq``-numbered. ``snapshot(session)`` folds the
  newest turn; ``since(session, seq)`` streams the deltas a reconnecting client
  missed; ``sessions()`` lists the journals this principal holds. This is what
  makes two sessions (or two devices on one session) coherent at once.
* a **per-principal snapshot**, ``live_turn.json`` (and ``live_turn.<id>.json``
  for a resolved non-owner), the legacy single-document view ``snapshot()``
  without a session still reads for one release. A session turn is mirrored into
  it, so an old client that never names a session keeps working.

The snapshot is kept **per principal**: the owner keeps ``live_turn.json`` and a
resolved non-owner principal (today, a Telegram family/partner) gets their own
``live_turn.<id>.json``. One person's prompt can therefore never surface in
another person's window -- the desktop only ever reads the owner's file.
"""
from __future__ import annotations

import fcntl
import json
import os
import pickle
import re
import tempfile
import threading
import time
import uuid
from pathlib import Path
from typing import Any, Optional

from freeda_core.access import principal_key


_BUFFER_LOCK = threading.RLock()
_PENDING: dict[str, dict[str, Any]] = {}
# turn id -> the file that turn belongs to, so event()/finish() land in the
# right principal's snapshot without the caller re-stating the principal.
_TURN_PATHS: dict[str, Path] = {}
# turn id -> (journal path, session id), for a session-scoped turn.
_TURN_JOURNAL: dict[str, tuple[Path, str]] = {}
# Turn ids we have already seen a cross-surface stop request for.
_STOPPED: set[str] = set()
_FLUSH_INTERVAL = 0.35
# A turn whose driver process is gone is stale at once; a legacy turn (one
# written before ``driver_pid`` existed) is only treated as abandoned after this
# long with no activity, to leave room for a long single tool call.
_STALE_AFTER_NO_PID = 900.0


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


def session_for(mode: str, client: Any = None) -> str:
    """The session a turn belongs to.

    Code turns share the Freeda conversation (the same key the phone reads, so a
    desktop code turn and a phone code turn land in one journal). Other modes
    use the client's active transcript; with no client, the mode name.
    """
    try:
        if str(mode or "") == "code":
            from freeda_app.runtime import code_backend

            return str(code_backend.conversation())
    except Exception:
        pass
    try:
        path = client.active_session_path() if client is not None else ""
        if path:
            return Path(str(path)).stem
    except Exception:
        pass
    return str(mode or "chat")


def _path(principal: Any = None) -> Path:
    """The snapshot file for ``principal`` (the owner's file when unset/owner)."""
    base = _base_path()
    key = principal_key(principal)
    if key == "owner":
        return base
    return base.with_name(f"{base.stem}.{_safe_key(key)}{base.suffix}")


def _turn_path(turn_id: str) -> Path:
    with _BUFFER_LOCK:
        return _TURN_PATHS.get(turn_id) or _base_path()


def _locked(path: Path):
    class Lock:
        def __enter__(self):
            path.parent.mkdir(parents=True, exist_ok=True)
            self.handle = path.with_suffix(path.suffix + ".lock").open("a+")
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_EX)
            return self

        def __exit__(self, *_exc):
            fcntl.flock(self.handle.fileno(), fcntl.LOCK_UN)
            self.handle.close()
    return Lock()


def _read(path: Path) -> dict[str, Any]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, ValueError):
        return {}


def _write(path: Path, data: dict[str, Any]) -> None:
    fd, name = tempfile.mkstemp(prefix=".live-turn-", suffix=".tmp", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as out:
            json.dump(data, out, ensure_ascii=False, separators=(",", ":"))
            out.flush()
            os.fsync(out.fileno())
        os.replace(name, path)
    finally:
        try:
            os.unlink(name)
        except FileNotFoundError:
            pass


def _merge_stream(prev: str, chunk: str) -> str:
    """Fold a streamed chunk, mirroring the phone's ``mergeLiveText``.

    OpenCode re-sends a part's whole text (cumulative), other backends send a
    delta: a chunk that already starts with what we hold replaces it, a repeat of
    the tail is ignored, anything else appends -- so nothing is doubled.
    """
    prev = str(prev or "")
    nxt = str(chunk or "")
    if not nxt:
        return prev
    if nxt.startswith(prev):
        return nxt
    if prev.endswith(nxt):
        return prev
    return prev + nxt


# The explicit status a surface shows while a turn runs. Deriving it here, from
# the same records every producer already journals, keeps the live socket, the
# phone's poll and history in step instead of each surface guessing.
PHASE_LABELS = {
    "thinking": "Thinking",
    "routing": "Routing",
    "reasoning": "Reasoning",
    "responding": "Responding",
    "tool": "Running a tool",
    "waiting": "Waiting for delegated work",
    "notice": "Notice",
    "brain_switch": "Switching brain",
    "complete": "Completed",
    "error": "Failed",
    "stopped": "Stopped",
}

_TOOL_LABELS = {
    "read": "Reading a file",
    "edit": "Editing a file",
    "write": "Editing a file",
    "patch": "Editing a file",
    "multiedit": "Editing a file",
    "shell": "Running a command",
    "bash": "Running a command",
    "exec": "Running a command",
    "terminal": "Running a command",
    "grep": "Searching the code",
    "search": "Searching the code",
    "glob": "Listing files",
    "list": "Listing files",
    "ls": "Listing files",
    "task": "Working on a task",
    "webfetch": "Fetching a page",
    "fetch": "Fetching a page",
    "websearch": "Fetching a page",
    "todo": "Updating the plan",
    "todowrite": "Updating the plan",
}


def _tool_label(name: str) -> str:
    return _TOOL_LABELS.get(str(name or "").lower()) or (
        f"Calling {name}" if name else "Calling a tool")


def _short_detail(value: Any, limit: int = 80) -> str:
    """A one-line hint for the status row: a command, a file name, an argument."""
    if value in (None, ""):
        return ""
    if isinstance(value, dict):
        for key in ("cmd", "command", "path", "file", "pattern", "query", "url", "target"):
            item = value.get(key)
            if item:
                text = str(item)
                if key in ("path", "file"):
                    text = os.path.basename(text)
                return text[:limit]
        try:
            return json.dumps(value, ensure_ascii=False, default=str)[:limit]
        except (TypeError, ValueError):
            return ""
    return str(value)[:limit].replace("\n", " ")


def phase_for(name: str, payload: Any = None) -> Optional[dict[str, Any]]:
    """The turn status one record puts the surface in, or None to keep the last.

    ``text``/``reasoning`` deltas arrive per chunk; returning the same phase is
    intentional -- callers dedupe on ``phase`` so a status is sent once per
    transition, while every delta still streams.
    """
    info = payload if isinstance(payload, dict) else {}
    if name == "delegation_wait":
        agents = info.get("agents") if isinstance(info.get("agents"), list) else []
        count = len(agents)
        label = (f"Waiting for {count} delegated "
                 f"{'report' if count == 1 else 'reports'}" if count
                 else "Waiting for delegated reports")
        return {"phase": "waiting", "label": label}
    if name == "text":
        return {"phase": "responding", "label": PHASE_LABELS["responding"]}
    if name == "reasoning":
        return {"phase": "reasoning", "label": PHASE_LABELS["reasoning"]}
    if name == "tool_start":
        tool = str(info.get("name") or "tool")
        return {"phase": "tool", "label": _tool_label(tool), "tool": tool,
                "detail": _short_detail(info.get("args"))}
    if name == "tool_end":
        tool = str(info.get("name") or "tool")
        return {"phase": "tool", "label": f"{tool} finished", "tool": tool,
                "detail": _short_detail(info.get("result"))}
    if name == "route":
        label = str(info.get("label") or "").strip()
        return {"phase": "routing",
                "label": f"Routing to {label}" if label else PHASE_LABELS["routing"]}
    if name == "notice":
        return {"phase": "notice",
                "label": str(info.get("label") or info.get("detail") or "Notice"),
                "detail": str(info.get("detail") or "")}
    if name == "brain_switch":
        label = str(info.get("label") or "").strip()
        return {"phase": "brain_switch",
                "label": f"Switching to {label}" if label else PHASE_LABELS["brain_switch"]}
    if name == "state":
        state = str(info.get("name") or "thinking").strip().lower()
        phase = state if state in PHASE_LABELS else "thinking"
        return {"phase": phase, "label": PHASE_LABELS[phase]}
    if name == "error":
        return {"phase": "error", "label": PHASE_LABELS["error"],
                "detail": str(info.get("error") or "")[:120]}
    return None


def _apply_ops(data: dict[str, Any], ops: list[tuple[str, Any]]) -> None:
    """Fold buffered stream events into ``data['blocks']``, in arrival order.

    The fold reads an ordered list of parts (thoughts, response streams, tool
    calls), so an in-between response is its own `Response` foldable once the
    turn lands in history or on another surface. Text/reasoning rewrite the
    trailing block of their own kind in place; every other event opens a block.
    """
    blocks = data.setdefault("blocks", [])
    for name, value in ops:
        status = phase_for(name, value)
        if status:
            data["phase"] = status["phase"]
            data["activity"] = {**status, "at": time.time()}
        if name == "text":
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "text":
                last["text"] = _merge_stream(str(last.get("text") or ""), value)
            else:
                blocks.append({"kind": "text", "text": str(value)})
        elif name == "reasoning":
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "reasoning":
                last["text"] = _merge_stream(str(last.get("text") or ""), value)
            else:
                blocks.append({"kind": "reasoning", "text": str(value)})
        elif name == "tool_start":
            info = value if isinstance(value, dict) else {}
            block: dict[str, Any] = {
                "kind": "tool", "name": str(info.get("name") or "tool"),
                "args": info.get("args")}
            # C5b: keep a sub-agent step's provenance on the block so an adopted
            # or reopened turn can nest it under its parent code_task card.
            for key in ("parent_call_id", "agent", "child_session"):
                if info.get(key):
                    block[key] = info[key]
            blocks.append(block)
        elif name == "tool_end":
            info = value if isinstance(value, dict) else {}
            tool = str(info.get("name") or "tool")
            result = info.get("result")
            result = "" if result is None else (
                result if isinstance(result, str)
                else json.dumps(result, ensure_ascii=False, default=str))
            last = blocks[-1] if blocks else None
            if last and last.get("kind") == "tool" and last.get("name") == tool:
                last["result"] = result[:240]
                last["error"] = info.get("error") is True
            else:
                blocks.append({"kind": "tool", "name": tool, "result": result[:240],
                               "error": info.get("error") is True})
        elif name in {"notice", "route", "brain_switch"}:
            info = value if isinstance(value, dict) else {}
            block: dict[str, Any] = {"kind": name,
                                     "name": str(info.get("label") or name),
                                     "data": info}
            if name == "notice":
                block["text"] = str(info.get("detail") or "")
            blocks.append(block)
        else:
            # Preserve every other non-content event in turn order too. The
            # journal's `events` array remains the raw source; this block makes
            # it available to transcript renderers after a restart/reopen.
            info = value if isinstance(value, dict) else {"value": value}
            event_name = (str(info.get("label") or name)
                          if str(name).startswith("delegation_") else str(name))
            blocks.append({"kind": "event", "name": event_name, "data": info})
    del blocks[:-200]


def _journal_lines(turn_id: str, at: float,
                   ops: list[tuple[str, Any]]) -> list[dict[str, Any]]:
    """Turn a flush's ordered ops into journal records."""
    rows: list[dict[str, Any]] = []
    for name, value in ops:
        if name in ("text", "reasoning"):
            rows.append({"at": at, "turn": turn_id, "type": name,
                         "data": {"text": value}})
        else:
            rows.append({"at": at, "turn": turn_id, "type": name, "data": value})
    return rows


def begin(prompt: str, source: str, mode: str = "chat",
          principal: Any = None, session: Any = None) -> Optional[str]:
    """Start a new live turn for ``principal`` and return its identifier.

    With ``session`` the turn is also journaled to that session's append-only
    file, so another surface on the same conversation can fold and follow it; the
    per-principal snapshot is still written as the compatibility read.
    """
    path = _path(principal)
    session = str(session or "").strip()
    turn_id = uuid.uuid4().hex
    now = time.time()
    data = {
        "id": turn_id, "source": str(source or "desktop"),
        "origin": str(source or "desktop"), "owner": str(source or "desktop"),
        "mode": str(mode or "chat"), "prompt": str(prompt or "")[:100_000],
        "status": "active", "started_at": now, "updated_at": now,
        "driver_pid": os.getpid(),
        "text": "", "reasoning": "", "events": [], "blocks": [],
        "phase": "thinking",
        "activity": {"phase": "thinking", "label": PHASE_LABELS["thinking"], "detail": ""},
    }
    if session:
        data["session"] = session
    try:
        journal = _journal_path(principal, session) if session else None
        with _BUFFER_LOCK:
            _TURN_PATHS[turn_id] = path
            if journal is not None:
                _TURN_JOURNAL[turn_id] = (journal, session)
        with _locked(path):
            _write(path, data)
        if journal is not None:
            _append_records(journal, [{
                "at": now, "turn": turn_id, "type": "turn", "id": turn_id,
                "session": session, "prompt": data["prompt"], "source": data["source"],
                "origin": data["origin"], "owner": data["owner"], "mode": data["mode"],
                "status": "active", "started_at": now,
                "driver_pid": data["driver_pid"],
            }])
        return turn_id
    except OSError:
        with _BUFFER_LOCK:
            _TURN_PATHS.pop(turn_id, None)
            _TURN_JOURNAL.pop(turn_id, None)
        return None


def event(turn_id: Optional[str], name: str, payload: Optional[dict] = None) -> None:
    """Append one progress event if this turn is still the current snapshot."""
    if not turn_id:
        return
    path = _turn_path(turn_id)
    try:
        info = payload if isinstance(payload, dict) else {}
        safe = json.loads(json.dumps(info, ensure_ascii=False, default=str))
        now = time.time()
        with _BUFFER_LOCK:
            pending = _PENDING.setdefault(
                turn_id,
                {"text": "", "reasoning": "", "events": [], "ops": [], "last_flush": 0.0})
            if name in {"text", "reasoning"}:
                chunk = str(info.get("text") or "")
                pending[name] = (pending[name] + chunk)[-(100_000 if name == "text" else 40_000):]
                pending["ops"].append((name, chunk))
                if now - pending["last_flush"] < _FLUSH_INTERVAL:
                    return
            else:
                pending["events"].append({"type": str(name), "data": safe, "at": now})
                pending["ops"].append((str(name), safe))
            pending["last_flush"] = now
            flush = {key: pending[key] for key in ("text", "reasoning", "events", "ops")}
            pending.update(text="", reasoning="", events=[], ops=[])
            with _BUFFER_LOCK:
                journal = _TURN_JOURNAL.get(turn_id)
            with _locked(path):
                data = _read(path)
                if data.get("id") == turn_id and data.get("status") == "active":
                    data["text"] = (data.get("text", "") + flush["text"])[-100_000:]
                    data["reasoning"] = (data.get("reasoning", "") + flush["reasoning"])[-40_000:]
                    data.setdefault("events", []).extend(flush["events"])
                    data["events"] = data["events"][-500:]
                    _apply_ops(data, flush["ops"])
                    data["updated_at"] = now
                    _write(path, data)
            if journal is not None:
                _append_records(journal[0], _journal_lines(turn_id, now, flush["ops"]))
    except OSError:
        return


def finish(turn_id: Optional[str], status: str = "complete", reply: str = "",
           error: str = "", note: str = "") -> None:
    """Mark a turn complete while retaining its final streamed context.

    ``error`` is for a turn that failed or was cut unexpectedly. ``note`` is a
    neutral, non-error closing line (for example a deliberate restart), so a
    planned end is not shown to the owner as a failure.
    """
    if not turn_id:
        return
    path = _turn_path(turn_id)
    status = status if status in {"complete", "error", "stopped"} else "complete"
    now = time.time()
    try:
        with _BUFFER_LOCK:
            pending = _PENDING.pop(turn_id, None)
            _TURN_PATHS.pop(turn_id, None)
            journal = _TURN_JOURNAL.pop(turn_id, None)
            _STOPPED.discard(turn_id)
        with _locked(path):
            data = _read(path)
            if data.get("id") == turn_id:
                if pending:
                    data["text"] = (data.get("text", "") + pending["text"])[-100_000:]
                    data["reasoning"] = (data.get("reasoning", "") + pending["reasoning"])[-40_000:]
                    data.setdefault("events", []).extend(pending["events"])
                    data["events"] = data["events"][-500:]
                    _apply_ops(data, pending.get("ops", []))
                data["status"] = status
                data["phase"] = status
                data["activity"] = {
                    "phase": status,
                    "label": PHASE_LABELS.get(status, str(status).title()),
                    "detail": str(error or "")[:120],
                    "at": now,
                }
                if reply:
                    data["reply"] = str(reply)[-100_000:]
                    if not data.get("text"):
                        data["text"] = data["reply"]
                elif status == "complete":
                    # A completed turn always has an answer: the last text block
                    # is the response (earlier text is narration). Recording it
                    # here keeps a surface that folds the journal from having to
                    # guess, and keeps narration out of the reply after a restart.
                    answer = _last_text_block(data.get("blocks") or [])
                    if answer:
                        data["reply"] = answer[-100_000:]
                if error:
                    data["error"] = str(error)[:4000]
                    # Recovery guidance is opt-in and status-only until every
                    # backend can prove its entire work tree has stopped.
                    try:
                        from freeda_app.runtime import turn_recovery

                        if turn_recovery.enabled() and status == "error":
                            data["recovery"] = turn_recovery.classify_failure(
                                error, str(data.get("mode") or "chat"))
                        else:
                            data.pop("recovery", None)
                    except Exception:
                        # A guidance renderer must never prevent a turn ending.
                        data.pop("recovery", None)
                if note:
                    data["note"] = str(note)[:4000]
                data["finished_at"] = now
                data["updated_at"] = now
                _write(path, data)
                # Carry the derived answer into the journal too, so a surface
                # that folds the journal sees the reply a completed turn got.
                reply = str(data.get("reply") or reply)
        if journal is not None:
            records = _journal_lines(turn_id, now, (pending or {}).get("ops", []))
            records.append({"at": now, "turn": turn_id, "type": "finish",
                            "status": status, "reply": str(reply or ""),
                            "error": str(error or ""), "note": str(note or ""),
                            "recovery": data.get("recovery") if error and status == "error" else None,
                            "cleanup_ack": (data.get("recovery") or {}).get("cleanup_ack")
                                if error and status == "error" else None,
                            "finished_at": now})
            _append_records(journal[0], records)
    except OSError:
        return


def record_recovery_status(turn_id: str, recovery: dict[str, Any],
                           principal: Any = None, session: Any = None) -> bool:
    """Persist a checked recovery state so live and history readers agree."""
    turn_id = str(turn_id or "").strip()
    if not turn_id or not isinstance(recovery, dict):
        return False
    session = str(session or "").strip()
    journal = _journal_path(principal, session) if session else None
    path = _path(principal)
    now = time.time()
    try:
        if journal is not None:
            latest = snapshot(principal, session)
            if (str(latest.get("id") or "") != turn_id
                    or str(latest.get("status") or "") not in {"error", "stopped"}):
                return False
            _append_records(journal, [{
                "at": now, "turn": turn_id, "type": "recovery_status",
                "data": {"recovery": recovery},
            }])
            stored = snapshot(principal, session)
            if stored.get("recovery") != recovery:
                return False
        with _locked(path):
            data = _read(path)
            if (data.get("id") == turn_id
                    and str(data.get("status") or "") in {"error", "stopped"}):
                data["recovery"] = recovery
                data["updated_at"] = now
                _write(path, data)
        return True
    except OSError:
        return False


def finish_all_local(status: str = "stopped", error: str = "",
                     note: str = "") -> int:
    """Finish every turn this process still owns; return how many were closed.

    A surface calls this just before a re-exec or shutdown: an in-place restart
    replaces the process without returning through the callers' ``finally``, so
    without it a turn would be left ``active`` in the snapshot and every window
    (and the phone) would show it as still running forever. Only turns begun in
    *this* process are touched, so another surface's turn is never disturbed.
    """
    with _BUFFER_LOCK:
        turn_ids = list(_TURN_PATHS.keys())
    closed = 0
    for turn_id in turn_ids:
        if _TURN_PATHS.get(turn_id) is None:
            continue
        finish(turn_id, status=status, error=error, note=note)
        if turn_id not in _TURN_PATHS:
            closed += 1
    return closed


def _driver_alive(pid: Any) -> bool:
    """Whether the process that began a turn is still running.

    Unknown or malformed pids read as alive, so a snapshot is never reconciled
    on a bad value; only a definite ``ProcessLookupError`` counts as gone.
    """
    try:
        pid = int(pid)
    except (TypeError, ValueError):
        return True
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        return True
    return True


def _reconcile(data: dict[str, Any]) -> dict[str, Any]:
    """Return ``data`` with a turn left ``active`` by a dead driver closed.

    A process that exits mid-turn (a crash, or an in-place restart that skips the
    stream's ``finally``) never calls ``finish``, so its turn would otherwise
    read ``active`` forever and a reconnecting window would keep adopting it.

    Two signals close it. First, a turn whose ``driver_pid`` names *this* process
    but is not in this process's live registry was stranded by an earlier image
    of the same PID -- an in-place restart (``os.execv``) keeps the PID -- so it
    is stale now. Second, a turn whose driver process is gone is stale; a legacy
    turn with no pid is only abandoned after a long quiet period. A definite
    reconcile is then persisted by :func:`snapshot`, so every reader -- the
    desktop window and the phone -- sees the same end.
    """
    if str(data.get("status")) != "active" or not data.get("id"):
        return data
    error = data.get("error") or "interrupted (the process running it exited)"
    stale = {"status": "error", "stale": True, "error": error}
    try:
        from freeda_app.runtime import turn_recovery

        if turn_recovery.enabled():
            stale["recovery"] = turn_recovery.classify_failure(
                error, str(data.get("mode") or "chat"))
    except Exception:  # noqa: BLE001 - guidance must never block a reconcile
        pass
    pid = data.get("driver_pid")
    if pid is not None:
        try:
            pid_int = int(pid)
        except (TypeError, ValueError):
            pid_int = None
        if pid_int == os.getpid():
            with _BUFFER_LOCK:
                running = str(data.get("id")) in _TURN_PATHS
            return data if running else {**data, **stale}
        return data if _driver_alive(pid_int) else {**data, **stale}
    last = data.get("updated_at") or data.get("started_at")
    try:
        last = float(last)
    except (TypeError, ValueError):
        return data
    if last and (time.time() - last) > _STALE_AFTER_NO_PID:
        return {**data, **stale}
    return data


def _persist_finish(journal: Path, data: dict[str, Any]) -> None:
    """Record a reconciled turn's end in its journal, so every reader agrees.

    Only called for a turn already judged stale (its driver is gone, or it was
    stranded by a same-PID restart), so a live turn is never touched. The
    recovery guidance travels with it, so the history fold shows the card.
    """
    now = time.time()
    _append_records(journal, [{
        "at": now, "turn": data.get("id"), "type": "finish",
        "status": data.get("status") or "error",
        "error": data.get("error") or "", "note": data.get("note") or "",
        "recovery": data.get("recovery") if isinstance(data.get("recovery"), dict) else None,
        "cleanup_ack": (data.get("recovery") or {}).get("cleanup_ack")
            if isinstance(data.get("recovery"), dict) else None,
        "finished_at": now,
    }])


def snapshot(principal: Any = None, session: Any = None) -> dict[str, Any]:
    """Return ``principal``'s latest turn snapshot, or an empty idle record.

    With no principal this is the owner's own snapshot: a caller that has not
    named a principal (the desktop, the phone) never reads another person's turn.
    With ``session`` the per-session journal's newest turn is folded instead, so
    two conversations no longer overwrite one another.
    """
    if session:
        path = _journal_path(principal, session)
        data = _fold_journal(_read_journal(path))
        if not data:
            return {"status": "idle", "events": []}
        out = _reconcile(data)
        if out.get("stale"):
            _persist_finish(path, out)
        out["step_count"] = fold_step_count(out.get("blocks") or [])
        return out
    path = _path(principal)
    try:
        with _locked(path):
            data = _read(path)
        if not data:
            return {"status": "idle", "events": []}
        # Reconcile outside the file lock: `_reconcile` takes `_BUFFER_LOCK`,
        # and `event` holds `_BUFFER_LOCK` while it waits for this file lock,
        # so nesting them here in the opposite order deadlocks both threads.
        out = _reconcile(data)
        if out.get("stale"):
            with _locked(path):
                current = _read(path)
                # Only close the turn we judged stale, and only if no writer
                # finished or replaced it while the lock was released.
                if (current and current.get("id") == data.get("id")
                        and str(current.get("status")) == "active"):
                    current.update({"status": out["status"], "stale": True,
                                    "error": out.get("error") or current.get("error") or "",
                                    "finished_at": time.time()})
                    if isinstance(out.get("recovery"), dict):
                        current["recovery"] = out["recovery"]
                    _write(path, current)
        out["step_count"] = fold_step_count(out.get("blocks") or [])
        return out
    except OSError:
        return {"status": "idle", "events": []}


def work_stopped(principal: Any = None, session: Any = None) -> tuple[bool, dict[str, Any]]:
    """Whether the newest turn's work is finished, with the snapshot it read.

    ``snapshot`` already reconciles a turn whose driver exited, so a status of
    ``complete``, ``error`` or ``stopped`` means the stream's caller returned and
    no local work is left to overlap. Only ``active`` still has work running.
    """
    snap = snapshot(principal, session)
    return (str(snap.get("status")) != "active"), snap


def elsewhere(principal: Any = None, session: Any = None) -> dict[str, Any]:
    """The newest active turn that belongs to a *different* session than ``session``.

    The per-principal document holds the latest ``begin`` across every
    conversation, so it is the cross-session view a client needs to notice a turn
    running in another chat while this one is idle. Returns an idle record when the
    newest turn is this session's, is finished, or carries no session.
    """
    data = snapshot(principal)
    mine = str(session or "").strip()
    theirs = str(data.get("session") or "").strip()
    if (str(data.get("status")) == "active" and data.get("id")
            and theirs and theirs != mine):
        return data
    return {"status": "idle", "events": []}


def since(principal: Any = None, session: Any = None,
          seq: Any = 0) -> list[dict[str, Any]]:
    """Journal records newer than ``seq`` for a reconnecting client.

    Returns the raw lines (each with its ``seq``), so a client can fold or apply
    only what it missed.
    """
    if not session:
        return []
    try:
        after = int(seq or 0)
    except (TypeError, ValueError):
        after = 0
    return [line for line in _read_journal(_journal_path(principal, session))
            if int(line.get("seq") or 0) > after]


def sessions(principal: Any = None) -> list[dict[str, Any]]:
    """The sessions ``principal`` has a journal for, newest first."""
    directory = _journal_dir(principal)
    try:
        files = list(directory.glob("*.jsonl"))
    except OSError:
        return []
    out = []
    for path in files:
        try:
            updated = path.stat().st_mtime
        except OSError:
            continue
        out.append({"session": path.stem, "updated": updated})
    out.sort(key=lambda row: row["updated"], reverse=True)
    return out


def owner(principal: Any = None) -> str:
    """The face that currently drives the latest turn, or "" when idle."""
    data = snapshot(principal)
    if not data.get("id"):
        return ""
    return str(data.get("owner") or data.get("source") or "")


def claim(turn_id: str, surface: str,
          principal: Any = None, session: Any = None) -> Optional[dict[str, Any]]:
    """Give ``surface`` ownership of an active turn (the "Work from here" button).

    The origin device keeps streaming; ownership only decides where approval
    cards are shown. Returns the updated snapshot, or None when the turn is
    gone, finished, or ``surface`` is empty.

    With ``session`` the claim is recorded in that conversation's journal, so a
    turn that is not the newest across sessions (the per-principal document only
    holds the latest) can still be taken over. Without it the legacy document is
    claimed, as before.
    """
    surface = str(surface or "").strip()
    if not turn_id or not surface:
        return None
    now = time.time()
    session = str(session or "").strip()
    if session:
        journal = _journal_path(principal, session)
        try:
            current = _fold_journal(_read_journal(journal))
            if current.get("id") != turn_id or current.get("status") != "active":
                return None
            _append_records(journal, [{
                "at": now, "turn": turn_id, "type": "claim",
                "owner": surface, "taken_over_at": now,
            }])
            _claim_legacy(turn_id, surface, principal, now)
            return _fold_journal(_read_journal(journal))
        except OSError:
            return None
    path = _path(principal)
    try:
        with _locked(path):
            data = _read(path)
            if data.get("id") != turn_id or data.get("status") != "active":
                return None
            data["owner"] = surface
            data["taken_over_at"] = now
            data["updated_at"] = now
            _write(path, data)
            return data
    except OSError:
        return None


def _claim_legacy(turn_id: str, surface: str, principal: Any, now: float) -> None:
    """Mirror a session claim into the per-principal document when it holds the
    same turn, so approval routing that still reads it sees the new owner."""
    path = _path(principal)
    try:
        with _locked(path):
            data = _read(path)
            if data.get("id") == turn_id and data.get("status") == "active":
                data["owner"] = surface
                data["taken_over_at"] = now
                data["updated_at"] = now
                _write(path, data)
    except OSError:
        pass


def _stop_path(turn_id: str) -> Path:
    return _live_dir() / f"stop-{_safe_key(str(turn_id))}"


def request_stop(turn_id: Optional[str]) -> bool:
    """Ask the process that owns ``turn_id`` to abort it.

    Any surface can drop this marker; the owner's event loop notices it at its
    next stream event and aborts the turn. This is how a turn started on one
    device is stopped from another.
    """
    if not turn_id:
        return False
    try:
        path = _stop_path(turn_id)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(str(turn_id), encoding="utf-8")
        return True
    except OSError:
        return False


def stop_requested(turn_id: Optional[str]) -> bool:
    """True once a stop was requested for ``turn_id``; clears the marker."""
    if not turn_id:
        return False
    if turn_id in _STOPPED:
        return True
    path = _stop_path(turn_id)
    try:
        if not path.exists():
            return False
    except OSError:
        return False
    _STOPPED.add(turn_id)
    try:
        path.unlink()
    except OSError:
        pass
    return True
