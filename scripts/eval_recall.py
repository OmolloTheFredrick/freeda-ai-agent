#!/usr/bin/env python
"""Deterministic eval for Phase 5 recall continuity (spec §12, §20.4–§20.6).

There is no model in the loop: a fixed "fake summariser" stands in for the
local model so the run is reproducible and offline. The harness plants a set of
facts, rotates the session's active segment three or more times, and then checks
the acceptance criteria from the implementation plan:

  * a fact planted before a rotation is recalled later with **no tool call**
    (the automatic pre-turn retrieval injects it);
  * pinned decisions/constraints survive every rotation **verbatim**;
  * a summariser failure neither delays a turn nor loses the segment, and the
    deterministic digest is still stored for recall;
  * a crash between writing the new segment and swapping the index pointer
    leaves the old active segment and its bytes intact;
  * a stale summary is ignored until it is regenerated.

Everything runs inside a throwaway ``FREEDA_HOME``; the real ``~/.freeda`` and
``~/.pyclaw`` are never read or written.

Run:
    .venv/bin/python scripts/eval_recall.py
Exit code 0 = all checks passed.
"""
from __future__ import annotations

import os
import shutil
import sys
import tempfile
import time
from pathlib import Path

REPO = Path(__file__).resolve().parents[1]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

_failures: list[str] = []
_checks = 0


def check(name: str, ok: bool, detail: str = "") -> None:
    global _checks
    _checks += 1
    mark = "PASS" if ok else "FAIL"
    print(f"[{mark}] {name}" + (f" — {detail}" if detail else ""))
    if not ok:
        _failures.append(name)


def _plain(text: str) -> str:
    """Strip FTS snippet highlight markers so a fact matches verbatim."""
    return str(text).replace("\u2039", "").replace("\u203a", "")


def _turns(n: int, start: int = 0) -> list[dict]:
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "content": f"turn {i}"} for i in range(start, start + n)]


def fake_summary(text: str) -> str:
    """A deterministic stand-in for the local model: echoes the raw digest."""
    return f"Goal: keep going\nOpen items:\n- continue\nDigest:\n{text[:400]}"


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="freeda-eval-recall-"))
    os.environ["FREEDA_HOME"] = str(tmp / "freeda-home")
    # Point the transcript readers at throwaway dirs before importing them.
    sessions = tmp / "sessions"
    sessions.mkdir()
    code = tmp / "code"
    (code / "conversations").mkdir(parents=True)

    from freeda_app.runtime import code_backend
    from freeda_app.runtime import freeda_sessions
    from freeda_core import archive, compaction, recall, segment, session_model

    freeda_sessions.session_dir = lambda: sessions          # type: ignore[assignment]
    freeda_sessions.INDEX_PATH = tmp / "sessions.json"      # type: ignore[assignment]
    code_backend.SESSIONS = code / "code_sessions.json"     # type: ignore[assignment]
    code_backend.CONVERSATION_DIR = code / "conversations"  # type: ignore[assignment]
    code_backend.SETTINGS = code / "code_backend.json"      # type: ignore[assignment]
    code_backend.LEGACY_COPILOT_SESSIONS = code / "copilot.json"  # type: ignore[assignment]

    owner = session_model.OWNER

    try:
        # ------------------------------------------------------------------ facts
        facts = {
            "vault": "the vault passphrase is quartz-harbor-77",
            "launch": "the launch date is 2026-12-01",
            "reviewer": "the reviewer is Ada Lovelace",
            "bucket": "the staging bucket is named freeda-staging-137",
        }
        session = "eval-chat"
        rotations = 0
        for cycle, (label, fact) in enumerate(facts.items()):
            rows = _turns(12, start=cycle * 100)
            rows[5] = {"role": "user", "content": fact}
            archive.ingest_rows(owner, session, f"{session}.live.jsonl", rows,
                                base=cycle * 100)
            compaction.compact_now(session, turns=rows, summariser=fake_summary,
                                   old_segment=f"{session}.live.jsonl")
            rotations += 1
        check("planted facts across >=3 rotations", rotations >= 3,
              f"{rotations} rotations, {len(segment.list_segments(owner, session))} segments")

        # ------------------------------------------------- recall with no tool call
        recalled = 0
        for label, fact in facts.items():
            key = fact.split()[-1]
            block = recall.retrieve_for_turn(f"what about {key}?", owner,
                                             session=session)
            if key in _plain(block):
                recalled += 1
        check("every fact recalled with no tool call", recalled == len(facts),
              f"{recalled}/{len(facts)}")

        # And the explicit tool path finds them too.
        tool_hits = sum(
            1 for fact in facts.values()
            if recall.session_recall(owner, fact.split()[-1],
                                     session=session)["results"])
        check("every fact also found by session_recall",
              tool_hits == len(facts), f"{tool_hits}/{len(facts)}")

        # ------------------------------------------------------ pinned verbatim
        pinned_session = "eval-pinned"
        pinned = {"decisions": ["use injection only, never a tool call"],
                  "constraints": ["never store secrets in the prompt"]}
        compaction.compact_now(pinned_session, turns=_turns(20), pinned=pinned,
                               summariser=fake_summary,
                               old_segment=f"{pinned_session}.live.jsonl")
        for cycle in range(1, 4):
            compaction.compact_now(pinned_session,
                                   turns=_turns(20, start=cycle * 1000),
                                   summariser=fake_summary)
        stored = freeda_sessions.record(pinned_session)["pinned"]
        handover = compaction.handover_for_session(pinned_session, consume=True)
        check("pinned decisions survive verbatim",
              stored.get("decisions") == pinned["decisions"]
              and all(d in handover for d in pinned["decisions"]))
        check("pinned constraints survive verbatim",
              stored.get("constraints") == pinned["constraints"]
              and all(c in handover for c in pinned["constraints"]))

        # ---------------------------------------- summariser failure is off-path
        def boom(_text: str) -> str:
            raise RuntimeError("model down")

        started = time.monotonic()
        result = compaction.compact_now("eval-boom", turns=_turns(20),
                                        summariser=boom)
        elapsed = time.monotonic() - started
        check("a failing summariser does not delay a turn", elapsed < 2.0,
              f"{elapsed * 1000:.0f} ms")
        check("the segment is still written on summariser failure",
              bool(result["to_segment"]))
        body = archive.summaries_for(owner, "eval-boom")[0]["body"] if \
            archive.summaries_for(owner, "eval-boom") else ""
        check("the deterministic digest is still stored for recall",
              "turn 0" in body)

        # ------------------------------------------- crash before index swap
        crash_session = "eval-crash"
        compaction.compact_now(crash_session, turns=_turns(12),
                               summariser=fake_summary,
                               old_segment=f"{crash_session}.live.jsonl")
        active = freeda_sessions.record(crash_session)["active_segment"]
        old_path = segment.segment_path(owner, crash_session,
                                        segment.index_of(active))
        before = segment.read_segment(old_path)

        original_save = freeda_sessions._save_index

        def explode(_data):
            raise OSError("crash before the pointer swap")

        freeda_sessions._save_index = explode  # type: ignore[assignment]
        try:
            compaction.compact_now(crash_session, turns=_turns(12, start=500),
                                   summariser=fake_summary)
        finally:
            freeda_sessions._save_index = original_save  # type: ignore[assignment]
        check("a crash before the swap leaves the old segment intact",
              freeda_sessions.record(crash_session)["active_segment"] == active
              and segment.read_segment(old_path) == before)
        check("the new segment was written first (harmless orphan)",
              segment.segment_path(owner, crash_session,
                                   segment.index_of(active) + 1).exists())

        # -------------------------------------------- stale summaries ignored
        summary_id = archive.add_summary(owner, session="eval-stale",
                                         segment="eval-stale.seg1.jsonl",
                                         turn_from=0, turn_to=5,
                                         body="the passcode is amber-otter-42")
        fresh = recall.session_recall(owner, "amber-otter-42",
                                      session="eval-stale")["results"]
        archive.mark_stale(owner, [summary_id])
        stale = recall.session_recall(owner, "amber-otter-42",
                                      session="eval-stale")["results"]
        check("a stale summary is ignored until regenerated",
              bool(fresh) and not stale)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    if _failures:
        print(f"FAILURES: {len(_failures)} of {_checks} — " + ", ".join(_failures))
        return 1
    print(f"OK: {_checks}/{_checks} checks passed")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
