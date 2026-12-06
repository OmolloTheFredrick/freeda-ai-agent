# 0162: Career agent CA0 — pre-checks and owner decisions

- Date: 2026-12-06
- Status: accepted
- Source: `docs/CAREER_AGENT_PLAN.md` CA0; owner asked to begin the track and
  answered the decisions (D5 with a specific policy)
- Deviation: the plan names this "decision 0132"; that number was taken long
  ago. This is the next free number (0162). Nothing else changes.

## Question
Which exact repo functions should the career tools use for owner checks, taint,
ephemeral scoring calls, Exa, route health, notices/push and CV import — and
which owner decisions are settled?

## Findings (verified 2026-12-06 at `ad1b701`)

1. **Owner check — no helper exists.** `freeda_core/access.py` has
   `OWNER_LOCAL` (`:56`), `Principal` (`:45`) and `current()` (`:67`), which
   raises `NoPrincipal` (`:36`). The repository's owner-only stores catch it and
   fall back, then compare the role
   (`freeda_core/reminders.py:61-66`, and the same shape in tasks/calendar).
   The career tools should do exactly that: `principal.role != "owner"` → refuse.
   `freeda_core/policy.py:85` (`decide`) already gates the tool by role/mode on
   each surface; compatibility mode allows only the owner (`:98`). **Correction:**
   the plan says "the exact check" as if a function existed; it does not.
2. **Taint is process-global, not per-turn.** `memory_file_tools._TAINT` is one
   dict (`:384`) set by `set_tainted` (`:387`) and read when the extractor
   decides proposals versus commits. It is reset only in the native-code priming
   path (`local_qwen_client.py:2792`). **Correction:** the daily loop must not
   call `set_tainted(True)` — it runs in the same bridge process as interactive
   turns and would silently stop their memory commits. Interactive career tools
   that read posting text may set it, but CA2 must add a per-turn reset (or make
   taint turn-scoped) before relying on it. Until then, career reads are treated
   as untrusted data in the prompt and never written to memory.
3. **`ephemeral=True` skips memory extraction — confirmed.** `persistent = not
   plan.lean and not ephemeral` (`local_qwen_client.py:2036`); transcript,
   prompt-detail and reasoning writes and `_extract_after_turn(session)`
   (`:2216`) are all under `persistent and self.persist`. Scoring should use
   `ephemeral=True`.
4. **Exa without a model turn.** `exa_tool._call_mcporter` (`:126`) is async and
   runs the `mcporter` subprocess off the event loop; `ExaSearchTool.execute`
   (`:255`) is the public wrapper returning a `ToolResult`. In the bridge loop,
   `await` the tool's `execute`; from a plain thread, `asyncio.run(...)` around
   it. **Caveat:** the result is trimmed **text** (`Title`/`URL`/body blocks,
   `_trim` at `:160`), not JSON — CA2 must parse it.
5. **Route health.** `brains.health(brain)` (`brains.py:1156`) returns
   `candidate_id -> {label, available, cooldown_s, failures, category}`; the
   `freeda brain health` CLI uses the same function
   (`freeda-cli/freeda_cli_brain.py:323`). The daily run skips scoring when no
   `utility` candidate is `available`.
6. **Notice and phone push.** `recent_notices.emit(notices, push=, notify=)`
   (`:257`); the bridge's notice loop already passes `push_event`
   (`mobile_bridge.py:1724`, `:1745`), and `push_event` (`:382`) broadcasts
   `{"type":"event", name, data}` to every connected phone. So a phone push path
   **exists**; the workspace handles `notice` events (CA6 locates its bridge
   method).
7. **PDF/DOCX CVs.** `pyclaw.agents.tools.office_tools` exposes `ReadPdfTool`
   (`:12`) and `ReadDocxTool` (`:71`) as `BaseTool` classes, not functions.
   `career_profile.import_cv` can call their `execute` (async) or reuse their
   libraries; markdown/text is read directly.
8. §2's other references re-verified: `LocalLMClient.chat` (`:3363`),
   `approvals.request_approval` (`approvals.py:337`), the daily-job precedent
   (`freeda_core/reflection.py`), and `freeda_core.paths.home()`.
9. All five flag names are unused (`grep -rn FREEDA_CAREER` → only this plan).

## Owner decisions (answered 2026-12-06)

| ID | Answer |
| --- | --- |
| D1 | Yes — in-repo modules; drop the external `job-hunt-agent` CLI. |
| D2 | No — the CV stays in `career/`, never mirrored into owner memory. |
| D3 | No dedicated `career` mode; use `work` and `chat`. |
| D4 | Dedicated persistent browser profile (not CDP to the real Chrome). |
| D5 | Freeda may fill a supported form and show the completed form for review; it must wait for approval before submitting. If the site blocks safe, reliable filling — or it is LinkedIn or Indeed Easy Apply — Freeda opens the page for manual completion. |
| D6 | Markdown only; PDF via pandoc only if installed. |
| D7 | Yes — approve the `CA0`–`CA6` track IDs. |
| D8 | Yes — add Playwright + Chromium at CA5 only. |
| D9 | 06:00 `Africa/Nairobi`. |
| D10 | `utility` tier, 40 postings per day. |

## Consequence
- CA0 is complete: baseline recorded (pytest **1,270 passed / 5 failed**;
  `eval_memory` **41/41**; `eval_recall` **11/11**) and the five tools are
  registered in `docs/TOOLS.md` as **planned**.
- CA2 carries two corrections: parse Exa text rather than JSON, and add a
  per-turn taint reset (or turn-scoped taint) before any career tool sets it.
- CA5 follows D5 exactly: no LinkedIn/Indeed Easy Apply automation, fill →
  review → approval → submit, otherwise open for the owner to finish.
- No code was written in CA0.

## Open questions / UNKNOWN
- Whether the workspace notice bridge method needs a new name or reuses the
  existing `notice` event path is left to CA6 (it depends on the final UI).
- Exact Exa posting fields (title/company/location/date) depend on the text
  format; CA2 must parse defensively and treat missing fields as unknown.