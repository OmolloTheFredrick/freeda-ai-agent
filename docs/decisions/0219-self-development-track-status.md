# 0219: Self-development track — what is built and what is not

- Date: 2026-12-17
- Status: confirmed
- Source: the owner asked "how far did we go with self-learning/self-research";
  grounded against the tree on `docs/self-development-status` (2026-12-17).

## Question

How much of the self-development track (S0–S8 in
`docs/FREEDA_SELF_DEVELOPMENT_PLAN.md`) is actually built?

## Finding

Only the deterministic daily reflection exists.

- **Built — S2 slice (`freeda_core/reflection.py`, decision 0027).** One grounded,
  owner-only page per day: gathers turns, git commits, shared media history,
  memories created that day, tool calls and working notes; writes
  `<principal>/reflections/YYYY-MM-DD.md` (0600) plus a `.json` sidecar; stores the
  headline as an `event` and the day's learned items as `lesson` memories
  (`_store_memories`, `:378`). It is deterministic — **no model**. Due at 21:00 EAT
  (`FREEDA_REFLECTION_HOUR`); `FREEDA_REFLECTION=0` disables it. Tools
  `reflection_run` / `reflection_get` (`agent.py:277`); loop
  `mobile_bridge._reflection_loop` (`:1711`); read by the daily brief
  (`brief._section_reflection`).
- **Not built.** `scheduler.py`, `autonomy.py`, `lessons.py`, `self_model.py`,
  `persona.py`, `user_model.py`, `curiosity.py`, `research.py`, `sources.py`,
  `graph.py`, `youtube.py`, `planner.py`, `briefing.py` and `scripts/eval_self.py`
  are all absent, and there are no `world.db` / `self.db` stores. So the
  self-research engine (curiosity → research → sourced world knowledge), the
  self-model/persona, the per-user models and the autonomy runtime are unbuilt.
- **Phase map.** S0 no; S1 partial (only `freeda_core/sessions_store.py`, W5 /
  decision 0142); S2 partial (the deterministic digest, not the model-driven
  candidate-lesson/verification engine); S3–S6 no; S7 partial (only
  `freeda_core/tasks.py`, decision 0157); S8 no.
- **Adjacent but not the S-track.** The task planner (goals/tasks) and sessions V2
  serve the same goals; the research *mode* (`exa_search`/`exa_agent`) is
  user-driven and read-only, not autonomous self-research.

## Consequence

- Status is recorded in `docs/IMPLEMENTATION_PLAN.md` (S0–S8, status partial), and
  the plan header now points there — before this, the track had no status entry.
- The next slice is scoped in **0220** (CUR0: proposal-only wonders). It deliberately
  runs ahead of the plan's S0-first order, so it is an owner decision.
- Highest decision was 0218.