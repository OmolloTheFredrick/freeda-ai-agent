"""Token and context-window metrics for every model turn Freeda makes.

One normalised *turn* row looks the same whatever produced it::

    {"ts", "src", "sid", "prov", "model", "in", "out", "rsn", "cr", "cw",
     "ctx", "cost", "est", "route"}

``in``/``out``/``rsn`` are prompt, output and reasoning tokens summed over
every model call in the turn, ``cr``/``cw`` are cache reads/writes, ``ctx``
is how full the context window was on the turn's last call, and ``est``
marks numbers estimated from text because the provider reported none.

Sources:

* ``~/.freeda/usage.jsonl`` -- Freeda's own ledger, appended by
  :func:`record_turn` from the orb/workspace client, the IDE and the terminal.
* ``~/.pyclaw/usage/usage.jsonl`` -- PyClaw's older ledger, used only for
  history that predates Freeda's (so turns are never counted twice).
* OpenCode's ``opencode.db`` -- read-only. OpenCode stores real per-message
  tokens, so code-mode turns are read from there rather than recorded again.

Readers are cached and incremental: the ledger is tailed by byte offset and
OpenCode rows are re-read only when their ``time_updated`` moves.
"""

from __future__ import annotations

import json
import os
import sqlite3
import threading
import time
from collections import defaultdict
from pathlib import Path
from typing import Any, Iterable, Optional

LEDGER = Path(os.environ.get("FREEDA_USAGE_LEDGER")
              or Path.home() / ".freeda" / "usage.jsonl").expanduser()
LEGACY = Path.home() / ".pyclaw" / "usage" / "usage.jsonl"

#: Sources whose sessions live in Freeda's own stores (everything but OpenCode).
FREEDA_SOURCES = ("freeda", "ide", "terminal", "pyclaw")
TURN_LIMIT = 300
SESSION_LIMIT = 200

_lock = threading.RLock()


def opencode_db() -> Path:
    override = os.environ.get("OPENCODE_DB")
    if override:
        return Path(override).expanduser()
    xdg = os.environ.get("XDG_DATA_HOME")
    base = Path(xdg).expanduser() if xdg else Path.home() / ".local" / "share"
    return base / "opencode" / "opencode.db"


def _int(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _num(value: Any) -> float:
    try:
        return max(0.0, float(value or 0.0))
    except (TypeError, ValueError):
        return 0.0


# ---------------------------------------------------------------------------
# Writing
# ---------------------------------------------------------------------------
def normalize_usage(usage: Any) -> dict[str, int]:
    """Map any provider's usage block onto ``in/out/rsn/cr/cw``.

    Accepts OpenAI (``prompt_tokens``...), PyClaw (``input_tokens``...) and
    OpenCode (``input``, ``cache.read``...) spellings, as dicts or objects.
    """
    if usage is None:
        return {}
    if not isinstance(usage, dict):
        dump = getattr(usage, "model_dump", None)
        usage = dump() if callable(dump) else getattr(usage, "__dict__", {})
    if not isinstance(usage, dict) or not usage:
        return {}

    def pick(*keys: str) -> int:
        for key in keys:
            if usage.get(key) is not None:
                return _int(usage.get(key))
        return 0

    prompt_details = usage.get("prompt_tokens_details") or usage.get("input_tokens_details") or {}
    output_details = usage.get("completion_tokens_details") or usage.get("output_tokens_details") or {}
    cache = usage.get("cache") if isinstance(usage.get("cache"), dict) else {}
    # Anthropic and OpenCode report input *without* the cached prefix; OpenAI
    # (and PyClaw, which copies prompt_tokens) count the cache inside it.
    # ``in`` is always the uncached part so in + cr + cw is the whole prompt.
    separate = pick("cache_read_tokens", "cache_read_input_tokens") or _int(cache.get("read"))
    inside = pick("cached_tokens") or _int((prompt_details or {}).get("cached_tokens"))
    prompt = pick("input_tokens", "prompt_tokens", "input")
    out = {
        "in": prompt if separate or not inside else max(0, prompt - inside),
        "out": pick("output_tokens", "completion_tokens", "output"),
        "rsn": pick("reasoning_tokens", "reasoning")
        or _int((output_details or {}).get("reasoning_tokens")),
        "cr": separate or inside,
        "cw": pick("cache_write_tokens", "cache_creation_input_tokens") or _int(cache.get("write")),
    }
    if not out["in"] and not out["out"]:
        total = pick("total_tokens")
        if total:
            out["in"] = total
    return out if any(out.values()) else {}


def add_usage(total: dict[str, int], usage: Any) -> dict[str, int]:
    """Accumulate one call's usage into a running per-turn total."""
    for key, value in normalize_usage(usage).items():
        total[key] = total.get(key, 0) + value
    return total


def record(row: dict[str, Any]) -> None:
    """Append one normalised turn to the ledger. Never raises."""
    try:
        with _lock:
            LEDGER.parent.mkdir(parents=True, exist_ok=True)
            with open(LEDGER, "a", encoding="utf-8") as handle:
                handle.write(json.dumps(row, ensure_ascii=False, separators=(",", ":")) + "\n")
    except Exception as exc:  # noqa: BLE001 - metrics must never break a turn
        print(f"[usage] could not record: {type(exc).__name__}: {exc}", flush=True)


def record_turn(*, source: str, session: str, provider: str, model: str,
                usage: Any = None, context: Optional[dict[str, Any]] = None,
                prompt_text: str = "", answer: str = "", route: str = "",
                title: str = "", cost: float = 0.0) -> Optional[dict[str, Any]]:
    """Record one finished turn, estimating from text when usage is missing.

    ``usage`` is the turn's (summed) usage; ``context`` is the
    :func:`context_utils.context_info` dict the gauge shows, whose ``used``
    becomes the row's ``ctx``.
    """
    tokens = normalize_usage(usage)
    estimated = not (tokens.get("in") or tokens.get("out"))
    if estimated:
        from freeda_app.runtime import context_utils

        out = context_utils.estimate_tokens(answer or "")
        used = _int((context or {}).get("used"))
        prompt = max(0, used - out) if used else context_utils.estimate_tokens(prompt_text or "")
        tokens = {"in": prompt, "out": out}
    ctx = _int((context or {}).get("used")) or sum(tokens.get(k, 0) for k in ("in", "out", "cr", "cw"))
    if not (tokens.get("in") or tokens.get("out")):
        return None
    row: dict[str, Any] = {
        "ts": round(time.time(), 3), "src": source or "freeda", "sid": session or "",
        "prov": provider or "", "model": model or "",
        "in": tokens.get("in", 0), "out": tokens.get("out", 0),
        "rsn": tokens.get("rsn", 0), "cr": tokens.get("cr", 0), "cw": tokens.get("cw", 0),
        "ctx": ctx, "est": bool(estimated or (context or {}).get("estimated")),
    }
    if route:
        row["route"] = route
    if title:
        row["title"] = title[:120]
    if cost:
        row["cost"] = round(float(cost), 6)
    if context:
        if context.get("limit"):
            row["limit"] = _int(context.get("limit"))
        if context.get("tps"):
            row["tps"] = _num(context.get("tps"))
    record(row)
    return row


# ---------------------------------------------------------------------------
# Reading (cached, incremental)
# ---------------------------------------------------------------------------
class _Ledger:
    """Tails a JSONL file by byte offset; restarts if it shrinks."""

    def __init__(self, path: Path) -> None:
        self.path = path
        self.offset = 0
        self.rows: list[dict[str, Any]] = []

    def read(self) -> list[dict[str, Any]]:
        try:
            size = self.path.stat().st_size
        except OSError:
            self.offset, self.rows = 0, []
            return self.rows
        if size < self.offset:
            self.offset, self.rows = 0, []
        if size == self.offset:
            return self.rows
        with open(self.path, "rb") as handle:
            handle.seek(self.offset)
            chunk = handle.read()
        end = chunk.rfind(b"\n") + 1  # leave a half-written line for next time
        for line in chunk[:end].splitlines():
            try:
                rec = json.loads(line)
            except (TypeError, ValueError):
                continue
            if isinstance(rec, dict):
                row = self.convert(rec)
                if row:
                    self.rows.append(row)
        self.offset += end
        return self.rows

    @staticmethod
    def convert(rec: dict[str, Any]) -> Optional[dict[str, Any]]:
        return rec if rec.get("ts") else None


class _LegacyLedger(_Ledger):
    @staticmethod
    def convert(rec: dict[str, Any]) -> Optional[dict[str, Any]]:
        ts = _num(rec.get("timestamp"))
        if not ts:
            return None
        tokens = normalize_usage(rec)
        return {"ts": ts, "src": "pyclaw", "sid": str(rec.get("session_id") or "pyclaw"),
                "prov": str(rec.get("provider") or ""), "model": str(rec.get("model") or ""),
                "in": tokens.get("in", 0), "out": tokens.get("out", 0), "rsn": tokens.get("rsn", 0),
                "cr": tokens.get("cr", 0), "cw": 0,
                "ctx": sum(tokens.get(k, 0) for k in ("in", "out", "cr")),
                "cost": _num(rec.get("estimated_cost_value")), "est": False}


class _OpenCode:
    """Read-only, incremental view of OpenCode's assistant messages."""

    _MESSAGES = """
        SELECT id, session_id, time_created, time_updated,
               json_extract(data, '$.model.id'), json_extract(data, '$.model.providerID'),
               json_extract(data, '$.tokens.input'), json_extract(data, '$.tokens.output'),
               json_extract(data, '$.tokens.reasoning'), json_extract(data, '$.tokens.cache.read'),
               json_extract(data, '$.tokens.cache.write'), json_extract(data, '$.cost'),
               json_extract(data, '$.finish')
        FROM session_message WHERE type = 'assistant' AND time_updated > ?
    """

    def __init__(self) -> None:
        self.rows: dict[str, dict[str, Any]] = {}
        self.sessions: dict[str, dict[str, Any]] = {}
        self.compactions: dict[str, int] = {}
        self.watermark = 0
        self.stamp: tuple = ()
        self.error = ""

    def _connect(self, path: Path) -> sqlite3.Connection:
        conn = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=2.0)
        conn.execute("PRAGMA query_only = 1")
        return conn

    def read(self) -> list[dict[str, Any]]:
        path = opencode_db()
        try:
            stamp = tuple(os.stat(p).st_mtime_ns for p in (path, Path(f"{path}-wal")) if p.exists())
        except OSError:
            stamp = ()
        if not stamp:
            return []
        if stamp == self.stamp:
            return list(self.rows.values())
        try:
            conn = self._connect(path)
            try:
                for (mid, sid, created, updated, model, prov, tin, tout, trsn, tcr, tcw,
                     cost, finish) in conn.execute(self._MESSAGES, (self.watermark,)):
                    self.watermark = max(self.watermark, _int(updated))
                    row = {"ts": _int(created) / 1000.0, "src": "opencode", "sid": sid,
                           "prov": prov or "", "model": model or "",
                           "in": _int(tin), "out": _int(tout), "rsn": _int(trsn),
                           "cr": _int(tcr), "cw": _int(tcw), "cost": _num(cost), "est": False,
                           "route": finish or ""}
                    # The prompt OpenCode sent is its fresh input plus the
                    # cached prefix; that is what fills the window.
                    row["ctx"] = row["in"] + row["cr"] + row["cw"] + row["out"]
                    if row["ctx"]:
                        self.rows[mid] = row
                    else:
                        self.rows.pop(mid, None)  # still streaming, or aborted
                self.sessions = {
                    sid: {"title": title or "", "dir": directory or "", "parent": parent or ""}
                    for sid, title, directory, parent in conn.execute(
                        "SELECT id, title, directory, parent_id FROM session_v2")
                }
                self.compactions = dict(conn.execute(
                    "SELECT session_id, count(*) FROM session_message "
                    "WHERE type = 'compaction' GROUP BY session_id").fetchall())
            finally:
                conn.close()
            self.stamp = stamp
            self.error = ""
        except sqlite3.Error as exc:
            # A schema change in a future OpenCode should cost us the code-mode
            # rows, not the whole panel.
            self.error = f"OpenCode usage unavailable: {exc}"
        return list(self.rows.values())


_ledger = _Ledger(LEDGER)
_legacy = _LegacyLedger(LEGACY)
_opencode = _OpenCode()


def turns() -> list[dict[str, Any]]:
    """Every known turn, oldest first."""
    with _lock:
        own = list(_ledger.read())
        first = min((r["ts"] for r in own), default=float("inf"))
        legacy = [r for r in _legacy.read() if r["ts"] < first]
        rows = legacy + own + _opencode.read()
    rows.sort(key=lambda r: r["ts"])
    return rows


def _freeda_titles() -> dict[str, str]:
    try:
        from freeda_app.runtime import freeda_sessions

        return {sid: str(rec.get("title") or "")
                for sid, rec in freeda_sessions._load_index().items() if isinstance(rec, dict)}
    except Exception:  # noqa: BLE001 - titles are cosmetic
        return {}


# ---------------------------------------------------------------------------
# Context for one session (the gauge)
# ---------------------------------------------------------------------------
def opencode_context(model: Any, tokens: Any, *, tps: float = 0.0) -> dict[str, Any]:
    """Gauge dict for one OpenCode step from its ``model`` and ``tokens``."""
    from freeda_app.runtime import context_utils

    model = model if isinstance(model, dict) else {}
    usage = normalize_usage(tokens)
    used = sum(usage.get(k, 0) for k in ("in", "out", "cr", "cw"))
    info = context_utils.context_info(str(model.get("providerID") or "opencode"),
                                      str(model.get("id") or model.get("modelID") or ""),
                                      used, tps=tps)
    info["turn"] = usage
    return info


def _totals(rows: Iterable[dict[str, Any]]) -> dict[str, Any]:
    total = {"turns": 0, "input": 0, "output": 0, "reasoning": 0, "cache_read": 0,
             "cache_write": 0, "cost": 0.0, "estimated": 0}
    for r in rows:
        total["turns"] += 1
        total["input"] += r.get("in", 0)
        total["output"] += r.get("out", 0)
        total["reasoning"] += r.get("rsn", 0)
        total["cache_read"] += r.get("cr", 0)
        total["cache_write"] += r.get("cw", 0)
        total["cost"] += r.get("cost", 0.0) or 0.0
        total["estimated"] += 1 if r.get("est") else 0
    total["cost"] = round(total["cost"], 4)
    return total


def _family(source: str) -> str:
    """OpenCode, Copilot and Codex sessions have their own ids; the rest share Freeda's."""
    return source if source in ("opencode", "copilot", "codex") else "freeda"


def session_context(source: str, session: str) -> Optional[dict[str, Any]]:
    """The gauge for a session: its last turn's fill plus session totals."""
    if not session:
        return None
    from freeda_app.runtime import context_utils

    fam = _family(source)
    rows = [r for r in turns() if r["sid"] == session and _family(r["src"]) == fam]
    if not rows:
        return None
    last = rows[-1]
    if last.get("limit") and not context_utils.is_known_model(last["prov"], last["model"]):
        # A window the backend reported (Copilot) outlives the process's table.
        context_utils.CONTEXT_WINDOWS.setdefault(context_utils._norm_provider(last["prov"]), {})[
            last["model"]] = _int(last["limit"])
    info = context_utils.context_info(last["prov"], last["model"], last["ctx"],
                                      tps=last.get("tps") or 0.0)
    if last.get("est"):
        info["estimated"] = True
    info["session"] = _totals(rows)
    info["session"]["peak"] = max(r["ctx"] for r in rows)
    return info


# ---------------------------------------------------------------------------
# The Usage panel
# ---------------------------------------------------------------------------
def _matches(row: dict[str, Any], *, source: str, model: str, since: float) -> bool:
    if since and row["ts"] < since:
        return False
    if model and row["model"] != model:
        return False
    if source in ("", "all"):
        return True
    if source == "freeda":
        return row["src"] in FREEDA_SOURCES
    return row["src"] == source


def summary(*, scope: str = "all", current: Optional[dict[str, Any]] = None,
            source: str = "all", model: str = "", days: float = 0,
            session: str = "", session_source: str = "") -> dict[str, Any]:
    """Everything the Usage panel shows, filtered.

    ``scope`` is ``current`` (only ``current``), ``past`` (everything else)
    or ``all``. ``session`` narrows the turn list to one session (a row the
    user clicked). ``days`` limits to the last N days (0 = all time).
    """
    from freeda_app.runtime import context_utils

    current = current or {}
    cur_key = (_family(str(current.get("source") or "freeda")), str(current.get("id") or ""))
    since = time.time() - float(days) * 86400 if days else 0.0
    every = turns()

    def in_scope(r: dict[str, Any]) -> bool:
        key = (_family(r["src"]), r["sid"])
        if scope == "current":
            return bool(cur_key[1]) and key == cur_key
        if scope == "past":
            return key != cur_key
        return True

    base = [r for r in every if in_scope(r) and _matches(r, source=source, model="", since=since)]
    rows = [r for r in base if not model or r["model"] == model]

    titles = _freeda_titles()
    oc_sessions = _opencode.sessions

    def title_of(src: str, sid: str, fallback: str = "") -> str:
        if src == "opencode":
            meta = oc_sessions.get(sid) or {}
            return meta.get("title") or fallback or sid
        return titles.get(sid) or fallback or sid

    # Sessions
    groups: dict[tuple, list] = defaultdict(list)
    for r in rows:
        groups[(_family(r["src"]), r["sid"])].append(r)
    sessions = []
    for (fam, sid), items in groups.items():
        last = items[-1]
        limit = _int(last.get("limit")) or context_utils.get_context_window(last["prov"], last["model"])
        named = next((r.get("title") for r in reversed(items) if r.get("title")), "")
        meta = oc_sessions.get(sid) or {} if fam == "opencode" else {}
        sessions.append({
            "id": sid, "source": last["src"], "title": title_of(last["src"], sid, named),
            "model": last["model"], "provider": last["prov"],
            "models": sorted({r["model"] for r in items if r["model"]}),
            **_totals(items),
            "peak": max(r["ctx"] for r in items), "last_ctx": last["ctx"], "limit": limit,
            "first": items[0]["ts"], "last": last["ts"],
            "compactions": _opencode.compactions.get(sid, 0) if fam == "opencode" else 0,
            "subagent": bool(meta.get("parent")),
            "current": (fam, sid) == cur_key,
        })
    sessions.sort(key=lambda s: s["last"], reverse=True)

    # Models
    by_model: dict[str, list] = defaultdict(list)
    for r in rows:
        by_model[r["model"] or "(unknown)"].append(r)
    models = []
    for name, items in by_model.items():
        last = items[-1]
        limit = _int(last.get("limit")) or context_utils.get_context_window(last["prov"], last["model"])
        models.append({
            "model": name, "provider": last["prov"], "limit": limit,
            "known": context_utils.is_known_model(last["prov"], last["model"]),
            **_totals(items),
            "sessions": len({(_family(r["src"]), r["sid"]) for r in items}),
            "avg_ctx": int(sum(r["ctx"] for r in items) / len(items)),
            "peak": max(r["ctx"] for r in items), "last": last["ts"],
        })
    models.sort(key=lambda m: m["input"] + m["output"], reverse=True)

    # Turns (newest first), optionally one session
    picked = rows
    if session:
        fam = _family(session_source or "freeda")
        picked = [r for r in rows if r["sid"] == session and _family(r["src"]) == fam]
    turn_rows = []
    for r in picked[-TURN_LIMIT:][::-1]:
        limit = r.get("limit") or context_utils.get_context_window(r["prov"], r["model"])
        turn_rows.append({
            "ts": r["ts"], "source": r["src"], "session": r["sid"],
            "title": title_of(r["src"], r["sid"], r.get("title", "")),
            "model": r["model"], "input": r["in"], "output": r["out"], "reasoning": r["rsn"],
            "cache_read": r["cr"], "cache_write": r["cw"], "ctx": r["ctx"], "limit": limit,
            "cost": r.get("cost", 0.0), "estimated": bool(r.get("est")),
            "route": r.get("route", ""),
        })

    # Daily totals for the chart (local days, up to 30 bars)
    span = int(days) if days else 30
    span = max(1, min(30, span))
    today = time.mktime(time.localtime()[:3] + (0, 0, 0, 0, 0, -1))
    daily = []
    for offset in range(span - 1, -1, -1):
        start = today - offset * 86400
        day_rows = [r for r in rows if start <= r["ts"] < start + 86400]
        daily.append({"day": time.strftime("%Y-%m-%d", time.localtime(start)),
                      "input": sum(r["in"] for r in day_rows),
                      "output": sum(r["out"] for r in day_rows),
                      "cache": sum(r["cr"] for r in day_rows),
                      "turns": len(day_rows)})

    totals = _totals(rows)
    totals["sessions"] = len(sessions)
    return {
        "ok": True,
        "generated": time.time(),
        "totals": totals,
        "models": models,
        "sessions": sessions[:SESSION_LIMIT],
        "turns": turn_rows,
        "daily": daily,
        "filters": {"models": sorted({r["model"] for r in base if r["model"]})},
        "current": {"source": cur_key[0], "id": cur_key[1],
                    "title": title_of(cur_key[0], cur_key[1]) if cur_key[1] else "",
                    "context": session_context(cur_key[0], cur_key[1]) if cur_key[1] else None},
        "warning": _opencode.error,
    }
