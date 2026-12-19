#!/usr/bin/env python
"""Hand-run checks for the memory features (M2–M7), through the tool surface.

Run with the project venv:

    .venv/bin/python test_memory_features.py

It lives in a throwaway ``FREEDA_HOME`` and redirects the session indexes, the
code conversations and the skill catalog, so the real ``~/.freeda`` and
``~/.pyclaw`` are never read or written. Each section prints PASS/FAIL and the
script exits non-zero if anything failed.

These are the checks behind the live prompts at the end: remember/recall,
inspect ("why did you say that"), the inbox, one-shot intents, forget, and the
whole chain across two compactions.
"""
from __future__ import annotations
import sys as _sys, pathlib as _pl
_sys.path.insert(0, str(_pl.Path(__file__).resolve().parents[2]))

import asyncio
import os
import shutil
import sys
import tempfile
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
if str(REPO) not in sys.path:
    sys.path.insert(0, str(REPO))

FAILURES: list[str] = []


def check(name: str, cond: bool, detail: object = "") -> None:
    print(("PASS " if cond else "FAIL ") + name + ("" if cond else f"  -> {detail!r}"))
    if not cond:
        FAILURES.append(name)


def _text(tool, args: dict) -> str:
    result = asyncio.run(tool.execute("harness", args))
    return result.content[0]["text"]


def _turns(n, start=0):
    return [{"role": "user" if i % 2 == 0 else "assistant",
             "content": f"turn {i}"} for i in range(start, start + n)]


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="freeda-memory-features-"))
    os.environ["FREEDA_HOME"] = str(tmp / "freeda-home")
    sessions = tmp / "sessions"
    sessions.mkdir()
    code = tmp / "code"
    (code / "conversations").mkdir(parents=True)
    skills = tmp / "skills"
    skills.mkdir()

    from freeda_app.runtime import code_backend
    from freeda_app.runtime import freeda_sessions
    from freeda_app.tools import skill_tools

    freeda_sessions.session_dir = lambda: sessions          # type: ignore[assignment]
    freeda_sessions.INDEX_PATH = tmp / "sessions.json"      # type: ignore[assignment]
    code_backend.SESSIONS = code / "code_sessions.json"     # type: ignore[assignment]
    code_backend.CONVERSATION_DIR = code / "conversations"  # type: ignore[assignment]
    code_backend.SETTINGS = code / "code_backend.json"      # type: ignore[assignment]
    code_backend.LEGACY_COPILOT_SESSIONS = code / "copilot.json"  # type: ignore[assignment]
    skill_tools.GLOBAL_SKILLS = skills / "freeda_skills.md"  # type: ignore[assignment]
    skill_tools.LOCK_FILE = skills / ".skills.lock"         # type: ignore[assignment]
    skill_tools.HISTORY = skills / "freeda_skill_history.jsonl"  # type: ignore[assignment]
    skill_tools.project_root = lambda: tmp                  # type: ignore[assignment]

    from freeda_core import (access, archive, audit, compaction, extract, mem,
                             recall, retrieve)
    from freeda_app.tools.memory_tier_tools import (ForgetTool, MemoryInboxListTool,
                                   MemoryInboxResolveTool, MemoryInspectTool,
                                   RecallTool, RememberTool)

    access.clear_cache()
    owner = "owner"
    try:
        # ---------------------------------------------------------- M2: remember + recall
        print("=== remember, then find it by a natural question ===")
        out = _text(RememberTool(), {
            "kind": "preference",
            "text": "when I ask for a comparison I want a table"})
        check("an explicit preference is saved active",
              "Remembered" in out and "proposal" not in out, out)
        out = _text(RecallTool(), {"query": "comparison table",
                                   "tiers": "long"})
        check("recall finds it", "table" in out, out)
        check("recall says why it matched", "[why:" in out, out)

        # ---------------------------------------------------------- L6: inspect
        print()
        print("=== where did that come from (L6) ===")
        archive.ingest_turn(owner, session="feat", segment="feat.jsonl", seq=0,
                            role="user", content="the staging port is 18800")
        turn_id = archive.search(owner, "staging port")[0]["id"]
        fact = mem.remember(owner, kind="fact", text="the staging port is 18800",
                            explicit=True, turn_id=turn_id)
        out = _text(MemoryInspectTool(), {"id": fact["id"]})
        check("inspect shows the item and status", "the staging port is 18800" in out, out)
        check("inspect shows the source pointer", "feat#feat.jsonl#0-0" in out, out)
        check("inspect quotes the owner's words", "you said:" in out, out)
        check("inspect shows the use count", "used 0 time(s)" in out, out)
        mem.note_used(owner, [fact["id"]])
        check("a use bumps the count",
              "used 1 time(s)" in _text(MemoryInspectTool(), {"id": fact["id"]}))

        # ---------------------------------------------------------- M4: inbox
        print()
        print("=== the inbox: inferred items wait for review ===")
        extract.from_turn(owner, user_text="I always seem to run the bridge on the tailnet.")
        extract.from_turn(owner, user_text="I usually reply in long paragraphs.")
        listing = _text(MemoryInboxListTool(), {})
        check("inferred items are proposals", "proposal" in listing, listing)
        proposals = mem.proposed(owner)
        check("two proposals are waiting", len(proposals) == 2, proposals)
        accepted = _text(MemoryInboxResolveTool(),
                          {"id": proposals[0]["id"], "accept": True})
        rejected = _text(MemoryInboxResolveTool(),
                          {"id": proposals[1]["id"], "accept": False})
        check("accept makes it active", "Accepted" in accepted, accepted)
        check("reject keeps it out of recall", "Rejected" in rejected, rejected)
        check("the inbox is empty again",
              "empty" in _text(MemoryInboxListTool(), {}))
        check("the rejected item is not offered",
              not mem.search(owner, "long paragraphs", statuses=("active",)))

        # ---------------------------------------------------------- X5: intents
        print()
        print("=== prospective memory: an intent fires once (X5) ===")
        once = mem.remember(owner, kind="intent", text="refresh the atlas",
                            trigger="project:freeda-ai", explicit=True)
        elsewhere = retrieve.for_turn("what is the status of things?", owner,
                                      project="/work/other")
        check("it stays quiet in another project",
              "refresh the atlas" not in elsewhere
              and mem.get(owner, once["id"])["status"] == "active")
        here = retrieve.for_turn("what is the status of things?", owner,
                                 project="/work/freeda-ai")
        check("it fires in its project", "refresh the atlas" in here, here)
        check("then it is done", mem.get(owner, once["id"])["status"] == "done")
        check("and it does not repeat",
              "refresh the atlas" not in retrieve.for_turn(
                  "what is the status of things?", owner,
                  project="/work/freeda-ai"))
        kept = mem.remember(owner, kind="intent", text="water the plants",
                            trigger="keyword:plants", repeat=True, explicit=True)
        retrieve.for_turn("the plants look dry", owner)
        check("a repeating intent stays active",
              mem.get(owner, kept["id"])["status"] == "active")

        # ---------------------------------------------------------- L7: forget
        print()
        print("=== forget: preview, then remove everywhere (L7) ===")
        mem.remember(owner, kind="fact", text="the bridge token is quokka137",
                     explicit=True)
        archive.ingest_turn(owner, session="bridge", segment="bridge.jsonl",
                            seq=0, role="user", content="the bridge token quokka137")
        preview = _text(ForgetTool(), {"query": "quokka137"})
        check("it previews the scope first", "removes 1 memory item" in preview, preview)
        done = _text(ForgetTool(), {"query": "quokka137", "confirm": True})
        check("confirm removes it", "Forgot 1 memory item" in done, done)
        check("the store is clean", mem.search(owner, "quokka137") == [])
        check("the archive is clean", archive.search(owner, "quokka137") == [])

        # ---------------------------------------------------------- X6: whole chain
        print()
        print("=== the whole chain, across two compactions (X6) ===")
        session = "chain"
        archive.ingest_rows(owner, session, f"{session}.jsonl", [
            {"role": "user", "content": "we use the segment format jsonl"},
            {"role": "user", "content": "avoid committing the segment cache to git"},
        ])
        mem.remember(owner, kind="fact",
                     text="we use the segment format jsonl", explicit=True)
        mem.remember(owner, kind="preference",
                     text="avoid committing the segment cache to git", explicit=True)
        keep_a = mem.remember(owner, kind="fact",
                              text="the segment format keeps a stable pointer",
                              explicit=False)
        drop = mem.remember(owner, kind="fact",
                            text="the segment format should be xml someday",
                            explicit=False)
        mem.accept(owner, keep_a["id"])
        mem.reject(owner, drop["id"])
        pinned = {"decisions": ["use the segment format jsonl"],
                  "constraints": ["avoid committing the segment cache to git"]}
        compaction.compact_now(session, turns=_turns(12), pinned=pinned,
                               old_segment=f"{session}.jsonl")
        compaction.compact_now(session, turns=_turns(12, start=100))
        check("the pinned constraint survives two compactions",
              "avoid committing the segment cache to git" in
              freeda_sessions.record(session)["pinned"]["constraints"])
        skill_tools.add_skill("segment-format", "when handling the segment format",
                              "1. use jsonl\n2. keep pointers")
        skill_tools.promote("segment-format", evidence="harness")
        block = retrieve.for_turn(
            "remind me how we handled the segment format and what to avoid",
            owner, session="later", max_items=20, budget_ratio_=0.5)
        check("the approved decision answers a week later",
              "we use the segment format jsonl" in block, block)
        check("the pinned constraint answers too",
              "avoid committing the segment cache to git" in block, block)
        check("the rejected proposal never reappears", "xml someday" not in block, block)
        check("the episode pointer is offered", f"({session}#" in block, block)
        check("the matching skill is offered",
              "[Skill match: segment-format" in block, block)

        # ---------------------------------------------------------- audit
        print()
        print("=== the audit log names ids, never content ===")
        events = {row.get("event") for row in audit.read()}
        check("remember/inspect/inbox/intent writes are recorded",
              {"remember", "inspect", "inbox_accept", "inbox_reject",
               "intent_fired"} <= events, sorted(events))
        raw = audit.audit_path().read_text(encoding="utf-8")
        check("no stored content lands in the log",
              "quokka137" not in raw and "refresh the atlas" not in raw)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    print()
    print("Try it live in Freeda:")
    for prompt in (
        "Remember that I prefer tables for comparisons.",
        "What do you know about the staging port?",
        "Why did you suggest a table? Where did that come from?",
        "Next time I open the freeda-ai project, remind me to refresh the atlas.",
        "Show me the memory inbox.",
        "Forget everything about the staging bridge.",
        "Remind me how we handled the segment format and what to avoid.",
    ):
        print(f"  - {prompt}")

    print()
    print("FAILURES:", FAILURES or "none")
    return 1 if FAILURES else 0


if __name__ == "__main__":
    raise SystemExit(main())