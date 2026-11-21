#!/usr/bin/env python
"""Live, non-destructive smoke test for Phase 4 against the real user data.

It reads the real transcripts (``~/.pyclaw/sessions`` and
``~/.freeda/conversations``) and the curated aimemory database, but writes only
inside a temporary ``FREEDA_HOME``: the session indexes are copied first, so the
real ``sessions.json`` / ``code_sessions.json`` / transcripts are never modified.
The script hashes every real input before and after and fails if anything moved.

Run:
    .venv/bin/python scripts/phase4_live_smoke.py
Exit code 0 = all checks passed.
"""
from __future__ import annotations

import hashlib
import os
import re
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

HOME = Path.home()
PYCLAW_SESSIONS = HOME / ".pyclaw" / "sessions"
FREEDA = HOME / ".freeda"
CONVERSATIONS = FREEDA / "conversations"

_failures: list[str] = []
_checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global _checks
    _checks += 1
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def _hash(path: Path) -> str:
    try:
        return hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError:
        return ""


def _snapshot() -> dict[str, str]:
    files: list[Path] = [
        FREEDA / "sessions.json",
        FREEDA / "code_sessions.json",
        FREEDA / "shared_chat.json",
    ]
    files += sorted(PYCLAW_SESSIONS.glob("*.jsonl"))
    files += sorted(CONVERSATIONS.glob("*.jsonl"))
    return {str(p): _hash(p) for p in files if p.exists()}


def main() -> int:
    before = _snapshot()
    print(f"Real inputs hashed: {len(before)} files\n")

    work = Path(tempfile.mkdtemp(prefix="freeda-live-smoke-"))
    home = work / "home"
    (home / "principals").mkdir(parents=True, exist_ok=True)
    (work / "locks").mkdir(exist_ok=True)

    # Copy the real indexes so a back-fill writes to the copies, not the originals.
    index_copy = work / "sessions.json"
    code_copy = work / "code_sessions.json"
    if (FREEDA / "sessions.json").exists():
        shutil.copy2(FREEDA / "sessions.json", index_copy)
    if (FREEDA / "code_sessions.json").exists():
        shutil.copy2(FREEDA / "code_sessions.json", code_copy)
    if (FREEDA / "shared_chat.json").exists():
        shutil.copy2(FREEDA / "shared_chat.json", home / "shared_chat.json")

    # Every env override must be set before the modules resolve their paths.
    os.environ.update({
        "FREEDA_HOME": str(home),
        "FREEDA_SESSIONS_INDEX": str(index_copy),
        "FREEDA_CODE_SESSIONS": str(code_copy),
        "FREEDA_CONVERSATIONS_DIR": str(CONVERSATIONS),
        "FREEDA_LOCK_DIR": str(work / "locks"),
        "FREEDA_AIMEMORY_DB": str(work / "aimemory.db"),
    })
    real_aimemory = REPO / "recall" / "aimemory.db"
    if real_aimemory.exists():
        shutil.copy2(real_aimemory, work / "aimemory.db")

    from freeda_core import archive, audit, recall  # noqa: E402  (env set above)

    live = sorted(PYCLAW_SESSIONS.glob("*.jsonl"))
    convs = sorted(CONVERSATIONS.glob("*.jsonl"))
    print(f"Live pyclaw transcripts : {len(live)}  (+{len(list(PYCLAW_SESSIONS.glob('*.bak')))} backups ignored)")
    print(f"Live code conversations : {len(convs)}")
    print(f"aimemory rows           : {_aimemory_rows()}\n")

    # 1. One-time redaction scan over real transcripts (counts only, never values).
    scan = archive.scan_transcripts(live + convs)
    check("redaction scan reports counts only",
          isinstance(scan.get("totals"), dict)
          and all(isinstance(v, int) for v in scan["totals"].values()),
          f"totals={scan['totals']}")

    # 2. Ingest every real transcript into the temp archive.
    counts = archive.ingest_all("owner", include_hidden=True)
    total = archive.count_turns("owner")
    check("live ingestion found turns", total > 0,
          f"pyclaw={counts['pyclaw']} code={counts['code']} turns={total}")

    # 3. Redaction is idempotent at rest: re-redacting stored rows changes nothing.
    idempotent = _redaction_idempotent()
    check("stored rows are already redacted (idempotent)", idempotent)

    # 4. Live FTS search returns a pointer for a real token.
    token = _first_token()
    if token:
        hits = archive.search("owner", token)
        check("live FTS search finds a real token", bool(hits),
              f"{token!r} -> {len(hits)} hit(s), first pointer "
              f"{hits[0]['session']}#{hits[0]['segment_stem']}#{hits[0]['seq']}"
              if hits else f"{token!r}")
    else:
        check("live FTS search finds a real token", False, "no text to sample")

    # 5. Pre-turn retrieval returns a [Relevant memory] block for a real question.
    if token:
        block = recall.retrieve_for_turn(
            f"what do you remember about the {token} plan?", "owner")
        check("live pre-turn retrieval injects a block",
              block.startswith("[Relevant memory]") and "(" in block,
              block.splitlines()[1][:90] + "..." if block else "empty")

    # 6. session_list sees owned sessions, hidden ones included.
    listed = recall.session_list("owner")
    check("live session_list returns sessions", bool(listed),
          f"{len(listed)} session(s)")

    # 7. Cascade forget on a temp copy blanks the row and audits by id.
    forget_ok = _forget_probe()
    check("live cascade forget blanks + audits (temp copy)", forget_ok)

    # 8. Real files were not modified.
    after = _snapshot()
    untouched = before == after
    changed = [p for p in before if before.get(p) != after.get(p)]
    check("real transcripts and indexes untouched", untouched,
          "" if untouched else f"changed: {changed[:3]}")

    print(f"\n{_checks - len(_failures)}/{_checks} checks passed.")
    if _failures:
        print("FAILURES: " + ", ".join(_failures))
        return 1
    print("FAILURES: none")
    shutil.rmtree(work, ignore_errors=True)
    return 0


def _aimemory_rows() -> int:
    import sqlite3
    path = REPO / "recall" / "aimemory.db"
    if not path.exists():
        return 0
    try:
        conn = sqlite3.connect(str(path))
        n = conn.execute("SELECT COUNT(*) FROM memories").fetchone()[0]
        conn.close()
        return int(n)
    except sqlite3.Error:
        return 0


def _redaction_idempotent() -> bool:
    from freeda_core import archive, redact
    with archive._connect("owner") as conn:
        rows = conn.execute(
            "SELECT content FROM turns WHERE content <> '' LIMIT 200").fetchall()
    return all(redact.redact(r["content"])[0] == r["content"] for r in rows)


def _first_token() -> str:
    from freeda_core import archive
    with archive._connect("owner") as conn:
        row = conn.execute(
            "SELECT content FROM turns WHERE length(content) > 40 "
            "ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return ""
    for token in re.findall(r"[A-Za-z]{6,}", row["content"]):
        if token.lower() not in {"memory", "relevant", "redacted", "assistant",
                                 "function", "opencode", "message", "content"}:
            return token
    return ""


def _forget_probe() -> bool:
    from freeda_core import archive, audit
    with archive._connect("owner") as conn:
        row = conn.execute(
            "SELECT id, content FROM turns WHERE deleted_at IS NULL "
            "ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return False
    turn_id = int(row["id"])
    outcome = archive.forget("owner", ids=[turn_id], confirm=True, aimemory=False)
    if outcome["turns"] != [turn_id]:
        return False
    with archive._connect("owner") as conn:
        after = conn.execute("SELECT content, deleted_at FROM turns WHERE id=?",
                             (turn_id,)).fetchone()
    if not (after and after["content"] == "" and after["deleted_at"]):
        return False
    return any(r.get("event") == "forget" and turn_id in (r.get("turn_ids") or [])
               for r in audit.read())


if __name__ == "__main__":
    raise SystemExit(main())
