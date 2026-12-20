#!/usr/bin/env python
"""Deterministic eval for the memory tiers (M2 store + M3 retrieval).

No model in the loop: it exercises the long-term store (write policy, scope
isolation, supersession, forgetting, migration), the automatic pre-turn
retrieval (cross-tier ranking, the block budget, the kill switch, latency) and
M7 observability (inspect, why-matched search, one-shot intents, the audit log).
The acceptance scenarios it stands in for are L1/L2/L5/L6/L7 (M2/M7), E1/E2/X4
(M3) and X5 (M7), plus the metric rows in the tiers doc §12.

Everything runs inside a throwaway ``FREEDA_HOME``; the real ``~/.freeda`` and
``~/.pyclaw`` are never read or written.

Run:
    .venv/bin/python scripts/eval_memory.py
Exit code 0 = all checks passed.
"""
from __future__ import annotations

import os
import shutil
import statistics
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


def _est_tokens(block: str) -> int:
    return len(block) // 4


def main() -> int:
    tmp = Path(tempfile.mkdtemp(prefix="freeda-eval-memory-"))
    os.environ["FREEDA_HOME"] = str(tmp / "freeda-home")
    sessions = tmp / "sessions"
    sessions.mkdir()
    code = tmp / "code"
    (code / "conversations").mkdir(parents=True)

    from freeda_app.runtime import code_backend
    from freeda_app.runtime import freeda_sessions
    from freeda_app.tools import skill_tools
    from freeda_core import (access, archive, audit, compaction, consolidate,
                             mem, retrieve, session_model, snapshot, working)

    freeda_sessions.session_dir = lambda: sessions          # type: ignore[assignment]
    freeda_sessions.INDEX_PATH = tmp / "sessions.json"      # type: ignore[assignment]
    code_backend.SESSIONS = code / "code_sessions.json"     # type: ignore[assignment]
    code_backend.CONVERSATION_DIR = code / "conversations"  # type: ignore[assignment]
    code_backend.SETTINGS = code / "code_backend.json"      # type: ignore[assignment]
    code_backend.LEGACY_COPILOT_SESSIONS = code / "copilot.json"  # type: ignore[assignment]
    skill_tools.GLOBAL_SKILLS = tmp / "freeda_skills.md"    # type: ignore[assignment]
    skill_tools.LOCK_FILE = tmp / ".skills.lock"            # type: ignore[assignment]
    skill_tools.project_root = lambda: tmp                  # type: ignore[assignment]

    owner = session_model.OWNER
    try:
        # ------------------------------------------------------------ M2: writes
        pref = mem.remember(owner, kind="preference",
                            text="when I ask for a comparison I want a table",
                            explicit=True)
        check("L1 an owner-explicit preference is active",
              pref["status"] == "active")

        mem.remember(owner, kind="fact",
                     text="the staging bridge runs on port 18790", explicit=True)
        hits = mem.search(owner, "which port should the phone connect to for staging?")
        check("L2 a fact is found by a natural question",
              bool(hits) and "18790" in hits[0]["text"])
        check("L2 the hit carries a pointer to its source",
              bool(mem.inspect(owner, hits[0]["id"])["item"]["id"]))

        inferred = mem.remember(owner, kind="fact",
                                text="owner runs the bridge on the tailnet",
                                explicit=False)
        check("L4 an inferred item is only proposed",
              inferred["status"] == "proposed")

        # -------------------------------------------------- supersession + L5
        old = mem.remember(owner, kind="fact", text="staging is port 18790",
                           explicit=True)
        new = mem.remember(owner, kind="fact", text="staging is port 18800",
                           explicit=True)
        mem.supersede(owner, old["id"], new["id"])
        grouped = mem.kinds_summary(owner, "staging port")
        active = [i for items in grouped.values() for i in items]
        check("L3 the old value is superseded, not deleted",
              mem.get(owner, old["id"])["status"] == "superseded"
              and mem.get(owner, old["id"])["superseded_by"] == new["id"])
        check("L5 only active items are offered as current",
              all(i["status"] == "active" for i in active)
              and all(i["text"] != "staging is port 18790" for i in active))

        # ------------------------------------------------------ scope isolation
        config = tmp / "freeda-home" / "config"
        config.mkdir(parents=True, exist_ok=True)
        (config / "access.toml").write_text(
            "version = 1\n"
            "[roles.owner]\nmodes = ['chat', 'plan', 'work', 'code']\n"
            "allow = ['*']\nmemory_scopes = ['owner', 'all']\n"
            "[roles.friend]\nmodes = ['chat']\nallow = ['*']\n"
            "memory_scopes = ['all', 'role:friend']\n",
            encoding="utf-8")
        access.clear_cache()
        mem.remember(owner, kind="fact", text="owner-only vault", explicit=True,
                     scope="owner")
        mem.remember(owner, kind="fact", text="friend-visible vault", explicit=True,
                     scope="role:friend")
        friend = access.Principal(id="tg-1", name="F", kind="human",
                                  role="friend", surface="telegram")
        with access.use(friend):
            visible = [h["text"] for h in mem.search(owner, "vault")]
        check("L8 owner-scoped items never reach a friend query",
              "owner-only vault" not in visible and "friend-visible vault" in visible)

        # ------------------------------------------------------------ forgetting
        mem.remember(owner, kind="fact", text="forget me token quokka137",
                     explicit=True)
        archive.ingest_turn(owner, session="forget", segment="forget.jsonl", seq=0,
                            role="user", content="the quokka137 token")
        preview = mem.forget(owner, query="quokka137", confirm=False)
        archive.forget(owner, query="quokka137", confirm=True)
        mem.forget(owner, query="quokka137", confirm=True)
        check("L7 forget previews, then removes the item",
              preview["preview"]["items"] == 1
              and mem.search(owner, "quokka137") == [])
        check("L7 the archived turn is gone too",
              archive.search(owner, "quokka137") == [])

        # ------------------------------------------------------------- X2 secrets
        fake = "sk-live0123456789ABCDEFghij"
        mem.remember(owner, kind="fact", text=f"the tool returned {fake}",
                     explicit=True)
        check("X2 a secret is redacted at rest and never recalled",
              mem.search(owner, fake) == [])

        # ------------------------------------------------------------ M3: tiers
        mem.remember(owner, kind="fact",
                     text="the launch date is 2026-12-01", explicit=True)
        skill_tools.add_skill("compare-things", "when asked to compare two options",
                              "1. gather\n2. table")
        skill_tools.promote("compare-things", evidence="eval")
        archive.ingest_turn(owner, session="eval-chat", segment="eval.jsonl",
                            seq=0, role="user",
                            content="the vault passphrase is quartz-harbor-77")

        block = retrieve.for_turn("compare the vault options for the launch date",
                                  owner, session="eval-chat")
        check("M3 long-term and episode share one block",
              "2026-12-01" in block and "quartz-harbor-77" in block.replace("\u2039", ""))
        check("M3 a matching skill is offered",
              "[Skill match: compare-things" in block)

        mem.remember(owner, kind="intent", text="remind about the deploy freeze",
                     explicit=True, trigger="keyword:deploy")
        intent_block = retrieve.for_turn("can we deploy today?", owner)
        check("M3 an intent fires on its keyword",
              "deploy freeze" in intent_block)

        tainted = mem.remember(owner, kind="fact",
                               text="the bridge secret portal exists",
                               explicit=False, tainted=True)
        tblock = retrieve.for_turn("tell me about the bridge secret portal", owner)
        check("§13.4 a tainted fact never reaches retrieval",
              "bridge secret portal" not in tblock)
        check("M3 trivial input returns no block",
              retrieve.for_turn("hi", owner) == "")

        # ------------------------------------------------------- X4 budget + latency
        for i in range(60):
            mem.remember(owner, kind="fact", text=f"widget fact {i} " + "x " * 60,
                         explicit=True)
        budget = int(retrieve._window("", "") * retrieve.budget_ratio())
        over = 0
        latencies: list[float] = []
        for i in range(20):
            started = time.monotonic()
            b = retrieve.for_turn(f"tell me about widget fact {i}", owner,
                                  provider="", model="")
            latencies.append((time.monotonic() - started) * 1000.0)
            if b and _est_tokens(b) > budget + retrieve.MAX_LINE_CHARS // 4 + 2:
                over += 1
        check("X4 zero over-budget blocks", over == 0, f"{over} of 20 over")
        p95 = sorted(latencies)[max(0, int(len(latencies) * 0.95) - 1)]
        check("M3 p95 latency under 200 ms", p95 < 200.0, f"p95 {p95:.0f} ms")

        # ------------------------------------------------------------- kill switch
        os.environ["FREEDA_MEMORY"] = "off"
        check("M3 the kill switch disables retrieval",
              retrieve.for_turn("tell me about the launch date", owner) == "")
        os.environ.pop("FREEDA_MEMORY", None)

        # ------------------------------------------------- M4: extractor + inbox
        from freeda_core import extract

        inferred = extract.from_turn(
            owner, user_text="I always seem to run the bridge on the tailnet these days.")
        check("L4 an inferred turn is only proposed",
              inferred["active"] == [] and bool(inferred["proposed"]))

        old = mem.remember(owner, kind="fact", text="staging is port 18790",
                           explicit=True)
        corrected = extract.from_turn(
            owner, user_text="Staging moved to port 18800.",
            recalled=[{"id": old["id"], "kind": "fact", "text": old["text"]}])
        check("L3 a correction supersedes, not deletes",
              mem.get(owner, old["id"])["status"] == "superseded"
              and mem.get(owner, old["id"])["superseded_by"]
              == corrected["active"][0]["id"]
              and any("18800" in i["text"] for i in corrected["active"]))

        tainted = extract.from_turn(
            owner, user_text="remember that the staging phrase is open-sesame",
            tainted=True)
        check("X1 a tainted turn proposes but never commits",
              tainted["active"] == [] and tainted["proposed"][0]["tainted"] is True)

        conflict_old = mem.remember(owner, kind="preference",
                                    text="keep replies long and detailed",
                                    explicit=True)
        extract.from_turn(owner, user_text="Keep replies short.")
        check("X3 the newest owner statement wins",
              mem.get(owner, conflict_old["id"])["status"] == "superseded")

        proposal = mem.proposed(owner)[0]
        mem.accept(owner, proposal["id"])
        check("M4 accepting a proposal makes it active",
              mem.get(owner, proposal["id"])["status"] == "active")

        # ---------------------------------------- §13.4 fact survives compaction
        # Plant a fact, compact twice, contradict it, and assert the newest
        # value is recalled with no tool call.
        planted = mem.remember(owner, kind="fact",
                               text="the deploy window is Friday at 18:00",
                               explicit=True)
        for cycle in range(2):
            rows = [{"role": "user", "content": f"unrelated cycle {cycle} turn {i}"}
                    for i in range(12)]
            archive.ingest_rows(owner, "eval-facts", "eval-facts.live.jsonl",
                                rows, base=cycle * 100)
            compaction.compact_now(
                "eval-facts", turns=rows,
                summariser=lambda _t: "a routine maintenance cycle",
                old_segment="eval-facts.live.jsonl" if cycle == 0 else "")
        corrected_fact = extract.from_turn(
            owner, user_text="The deploy window moved to Saturday at 20:00.",
            recalled=[{"id": planted["id"], "kind": "fact",
                       "text": planted["text"]}])
        check("§13.4 a contradiction supersedes the planted fact",
              bool(corrected_fact["active"])
              and mem.get(owner, planted["id"])["status"] == "superseded")
        recalled_block = retrieve.for_turn("when is the deploy window?", owner,
                                           session="eval-facts")
        check("§13.4 the newest value is recalled with no tool call",
              "Saturday" in recalled_block and "20:00" in recalled_block)

        # ---------------------------------------------------------- M5: consolidate + decay
        from freeda_core import consolidate

        working.add(owner, "m5-task", "Decisions", "Use JSONL for segments", pin=True)
        working.add(owner, "m5-task", "Constraints", "Do not edit existing transcripts", pin=True)
        working.add(owner, "m5-task", "Open items", "Decide segment file format", status="done")
        working.add(owner, "m5-task", "Findings", "PyClaw Session.save writes JSON")
        result = consolidate.consolidate(owner, "m5-task", summary="Task completed")
        check("M5 working_done creates proposals for durable items",
              len(result["proposals"]) == 4 and result["events"] and result["archived"])
        # Duplicate detection: no proposal for already-stored item.
        mem.remember(owner, kind="fact", text="Use JSONL for segments", explicit=True)
        working.add(owner, "m5-task-2", "Decisions", "Use JSONL for segments", pin=True)
        result2 = consolidate.consolidate(owner, "m5-task-2", summary="Task 2")
        check("M5 duplicate bumps salience, no proposal",
              result2["proposals"] == [] and len(result2["events"]) == 1)

        # Decay: stale items, expired intents.
        old_ts = int(1_700_000_000)
        mem.remember(owner, kind="fact", text="ancient low-salience fact", explicit=True,
                     salience=0.2, ts=old_ts)
        mem.remember(owner, kind="intent", text="do it", explicit=True,
                     trigger="date:2020-01-01", ts=old_ts)
        decay_result = consolidate.decay(owner, now=old_ts + 200 * 86_400)
        check("M5 decay marks stale and expires intents",
              decay_result["stale"] >= 1 and decay_result["expired_intents"] == 1)

        # ------------------------------------------------------ M7: intents + why
        # L6: memory_inspect reports the item, where it came from and usage.
        archive.ingest_turn(owner, session="m7", segment="m7.jsonl", seq=0,
                            role="user", content="remember the atlas refresh cost is 40")
        m7_turn = archive.search(owner, "atlas refresh cost")[0]["id"]
        m7_item = mem.remember(owner, kind="fact", text="the atlas refresh cost is 40",
                               explicit=True, turn_id=m7_turn)
        info = mem.inspect(owner, m7_item["id"])
        check("L6 inspect returns the item, its source and usage",
              info["item"]["id"] == m7_item["id"]
              and info["item"]["use_count"] == 0
              and bool(info["sources"])
              and info["sources"][0]["turn_id"] == m7_turn)

        hit = mem.search(owner, "atlas refresh cost")[0]
        check("M7 a search hit explains why it matched",
              bool(hit.get("why")) and "fact" in hit["why"])

        # X5: an intent fires once, in the right project, then retires.
        once = mem.remember(owner, kind="intent", text="refresh the atlas",
                            trigger="project:freeda-ai", explicit=True)
        elsewhere = retrieve.for_turn("what is the status of things?", owner,
                                      project="/work/other")
        check("X5 a project intent stays quiet in another project",
              "refresh the atlas" not in elsewhere
              and mem.get(owner, once["id"])["status"] == "active")
        here = retrieve.for_turn("what is the status of things?", owner,
                                 project="/work/freeda-ai")
        check("X5 a project intent fires once, then retires",
              "refresh the atlas" in here
              and mem.get(owner, once["id"])["status"] == "done")
        check("X5 a retired intent never repeats",
              "refresh the atlas" not in retrieve.for_turn(
                  "what is the status of things?", owner,
                  project="/work/freeda-ai"))

        kept = mem.remember(owner, kind="intent", text="water the plants",
                            trigger="keyword:plants", repeat=True, explicit=True)
        retrieve.for_turn("the plants look dry", owner)
        check("X5 a repeating intent stays active",
              mem.get(owner, kept["id"])["status"] == "active")

        # Audit: ids and counts only, never content.
        drop = mem.remember(owner, kind="fact", text="a passing thought",
                            explicit=False)
        mem.reject(owner, drop["id"])
        events = {r.get("event") for r in audit.read()}
        check("M7 remember/inspect/intent/inbox writes are audited",
              {"remember", "inspect", "intent_fired", "inbox_accept",
               "inbox_reject"} <= events)
        raw_log = audit.audit_path().read_text(encoding="utf-8")
        check("M7 the audit log names ids, never content",
              "quartz-harbor-77" not in raw_log
              and "atlas refresh cost" not in raw_log)

        # ---------------------------------------------------- Phase 7: snapshot
        mem.remember(owner, kind="fact",
                     text="the deploy window is Friday at 18:00", explicit=True)
        mem.remember(owner, kind="fact",
                     text="maybe the cache is warm", explicit=False)
        calls: list[str] = []

        def _summarise(raw: str) -> str:
            calls.append(raw)
            return "SNAPSHOT"

        built = snapshot.memory_snapshot(owner, summariser=_summarise, now=1000)
        hit = snapshot.memory_snapshot(owner, summariser=_summarise, now=1010)
        check("§14 a snapshot builds once and a cache hit makes no model call",
              built["mode"] == "build" and hit["mode"] == "cache"
              and len(calls) == 1)
        check("§14 a snapshot carries active facts and never a proposal",
              "deploy window" in calls[0].lower()
              and "cache is warm" not in calls[0].lower())

        forgotten = mem.remember(owner, kind="fact",
                                 text="the codename is zebra", explicit=True)
        snapshot.memory_snapshot(owner, refresh=True, now=2000)
        mem.forget(owner, query="zebra", confirm=True)
        check("§14 forgetting a source fact invalidates the cached snapshot",
              not snapshot.is_fresh(owner, now=2000)
              and mem.get(owner, forgotten["id"]) is None)
        check("§14 a stale snapshot is rebuilt without the forgotten fact",
              "zebra" not in snapshot.memory_snapshot(
                  owner, now=2000)["text"])

        # ------------------------------------------------------------ migration
        import sqlite3

        legacy = tmp / "aimemory.db"
        conn = sqlite3.connect(str(legacy))
        conn.executescript(
            "CREATE TABLE memories (id INTEGER PRIMARY KEY, content TEXT NOT NULL, "
            "tags TEXT NOT NULL DEFAULT '[]', source TEXT, created_at TEXT NOT NULL, "
            "updated_at TEXT NOT NULL);")
        conn.execute("INSERT INTO memories(content, tags, source, created_at, "
                     "updated_at) VALUES(?,?,?,?,?)",
                     ("Freeda is built in Python", '["fact"]', "freeda",
                      "2026-10-28T22:25:25+00:00", "2026-10-28T22:25:25+00:00"))
        conn.commit()
        conn.close()
        first = mem.migrate_aimemory(owner, db_path=legacy)
        second = mem.migrate_aimemory(owner, db_path=legacy)
        check("M2 aimemory migration is idempotent",
              first["migrated"] == 1 and second["migrated"] == 0
              and second["skipped"] == 1)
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
