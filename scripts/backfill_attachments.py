"""Put attachments back into code turns logged before they were recorded.

Code-mode turns on Copilot and Codex used to be logged with their
``<attachments>`` block stripped, so history showed no files. The staged copies
are still on disk, so each one is matched to the user turn it arrived with (the
next turn after the file was written) and the block is restored.

    python backfill_attachments.py            # report what would change
    python backfill_attachments.py --write    # rewrite the logs
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[1]))

import json
import sys
import time
from pathlib import Path

from freeda_app.runtime import attachments
from freeda_app.runtime import code_backend

# A staged file belongs to the next user turn, which lands seconds later.
WINDOW = 180.0


def staged_files() -> list[tuple[float, Path]]:
    found = []
    for path in attachments.STAGING_DIR.rglob("*"):
        if path.is_file() and path.name != "recent.json":
            found.append((path.stat().st_mtime, path))
    return sorted(found)


def backfill(log: Path, files: list[tuple[float, Path]], write: bool) -> int:
    rows = []
    for line in log.read_text(encoding="utf-8", errors="replace").splitlines():
        if line.strip():
            try:
                rows.append(json.loads(line))
            except ValueError:
                return 0  # a log we cannot rewrite safely
    turns = [(i, r) for i, r in enumerate(rows)
             if r.get("role") == "user" and "<attachments>" not in str(r.get("content") or "")]
    changed = 0
    for mtime, path in files:
        later = [(r.get("ts", 0) - mtime, i) for i, r in turns if 0 <= r.get("ts", 0) - mtime <= WINDOW]
        if not later:
            continue
        _, index = min(later)
        meta = attachments.describe(path)
        meta["name"] = path.name.split("-", 1)[-1]
        rows[index]["content"] = (str(rows[index].get("content") or "")
                                  + attachments.format_block([meta], inline_text=False))
        turns = [(i, r) for i, r in turns if i != index]
        changed += 1
        when = time.strftime("%Y-%m-%d %H:%M", time.localtime(mtime))
        print(f"  {when}  {meta['name']} -> {str(rows[index]['content'])[:50]!r}")
    if changed and write:
        log.with_suffix(log.suffix + ".bak").write_text(log.read_text(encoding="utf-8"), encoding="utf-8")
        log.write_text("".join(json.dumps(r, ensure_ascii=False) + "\n" for r in rows), encoding="utf-8")
    return changed


def main() -> int:
    write = "--write" in sys.argv[1:]
    files = staged_files()
    if not files:
        print("No staged attachments were found.")
        return 0
    total = 0
    for log in sorted(code_backend.CONVERSATION_DIR.glob("*.jsonl")):
        print(log.name)
        total += backfill(log, files, write)
    print(f"\n{total} turn(s) {'updated' if write else 'would change'}.")
    if total and not write:
        print("Re-run with --write to apply.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
