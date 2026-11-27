# Live steering: new prompts during a running turn

Date: 2026-11-25 (rev 1)
Status: plan, not built. Written for the implementing coding agent.
Companions: `docs/LIVE_TURNS_AND_CHAT_FOLDS.md` (live journal, routed stop),
`docs/MODEL_ROUTING_PLAN.md` (tiers, `tier="utility"`), `docs/IMPLEMENTATION_PLAN.md`
(C-track, approvals, policy), `docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md` (track ordering).
Authority: Spec v3 for principals, taint and policy. Where this plan and the code disagree
on fact, the code wins and the finding goes into a decision record.

Grounding rule (same as the master plan): every "exists today" claim carries a file or
command you observed. Anything you did not observe is **UNKNOWN**, with what you checked.
The `file:line` references below were taken from earlier documents and a prior survey and
may have drifted. Re-verify each one before relying on it.

---

## 0. Goal

Today, a prompt sent while a turn is running is either refused or waits on the sending lock,
and the only control is Stop. The goal is that Freeda accepts a new message at any time and
decides what it means for the turn in progress:

| Disposition | Meaning |
| --- | --- |
| **QUEUE** | Independent of the current work. Run it as the next turn, in order. |
| **ADD** | Compatible with the current work. Fold it into the running turn at the next safe boundary. |
| **ADOPT** | Changes the direction. End the current line of work at a safe boundary, keep what was done, and continue in the new direction. |
| **ASK** | Ambiguous or conflicting. Ask the user a short question without losing the message. |
| **APPROVE** | The new direction needs something the current grant or budget does not allow. Ask through the approvals broker. |
| **STOP** | An explicit stop. Use the existing abort path. |

The user must always be able to see what Freeda decided and why, and a message must never be
silently lost or silently acted on beyond the user's intent.

## 1. Non-goals

- No change to the existing Stop behaviour, which stays a hard abort.
- No automatic mode switching or grant widening (Spec v3 "no self-escalation"). Steering can
  request a wider grant only through the approvals broker.
- No steering of the non-native code backends (flag `FREEDA_CODE_NATIVE=0`, where a turn is one
  opaque `opencode run`). There the only dispositions are QUEUE and STOP.
- No UI work before the server contract exists (ST6).

## 2. What the earlier documents say exists (verify each)

| Fact | Source | To verify |
| --- | --- | --- |
| The bridge's `TURN_LOCK` guards sending, not navigation | live-turns doc §0, `mobile_bridge.py:1165` | Read `run_chat`; what happens to a send during a live turn today |
| Phone Stop calls `chat.stop` then `client.abort()` | live-turns doc §6.3, `mobile_bridge.py:1236` | Same, and the routed-stop path added in Phase 2 |
| `LocalLMClient.abort()` sets `_abort` and cancels the in-flight future; the cancel reaches tools and their `finally` blocks | C0 probe, `local_qwen_client.py:1156-1168` | Re-run the probe test if the file moved |
| `assistant.ask` is the turn entry; it starts a live turn and calls `client.chat(..., modes, principal)` | base plan, `assistant.py:249-284` | Read it |
| Live turns are journaled per session at `~/.freeda/live/<principal>/<session>.jsonl` with `seq`, `since()` | live-turns doc, Phase 1 | Read `live_turn.py` |
| Installed PyClaw `run_agent(prompt, session, model, tools, system_prompt, max_turns, abort_event, *, interrupt_ctx, plan, runtime_context, session_key, context_manager, ...)`; `abort_event` exists; **the meaning of `interrupt_ctx` is UNKNOWN** | C0 probe | Read `.venv/lib/python3.12/site-packages/pyclaw/agents/runner.py` |
| Approvals broker: default timeout 300 s, no UI and no TTY denies at once, requests carry `meta` | C0 probe, `approvals.py` | Read it |
| `chat_no_think(..., tier="utility")` threads an explicit tier to a background call | routing plan P4 | Read the call sites |
| `code_task` cancel: adapter `cancel()` plus the OpenCode server interrupt; Codex `turn/interrupt`; Copilot `session.abort()`; `needs_approval` and `quota` statuses with partial results | base plan C3/C4 | Read `code_task_tools.py` |
| A "question tool" exists (sessions named "Question tool fruit choice") | screenshot only | Find it; how it renders and returns an answer |
| Typed chat text can never be an approval | Spec v3 broker rules | Confirm |

## 3. ST0: read-only investigation (do first, report before coding)

Write nothing. Answer each with evidence or UNKNOWN:

1. **Send during a live turn.** Trace what the phone and the desktop workspace do today when the
   user submits while a turn runs: refused, queued, or blocked on a lock? Cite lines.
2. **Safe boundaries in the PyClaw loop.** In the installed `runner.py`, where does the loop
   iterate (model call, tool call, next model call)? What does `interrupt_ctx` do? Is there any
   hook between iterations, any queue of pending user messages, or any way to append a message to
   `SessionManager` mid-run? Can `abort_event` stop at an iteration boundary without dropping the
   partial assistant message?
3. **Tool-result channel.** Do Freeda tools go through one wrapper (for example in
   `policy.filter_tools` or `context.combined_tools`) where text could be appended to the next
   tool result? (Fallback only, see §5.3 option B.)
4. **Streaming without tools.** For a chat turn that is plain text streaming, what is the
   cancel granularity, and does an aborted stream keep its partial text?
5. **`code_task` while running.** Which events does the orchestrator see while a `code_task` is
   awaited? What does `cancel` return (partial `CodeResult`, `status=cancelled`)? Does Codex's
   app-server accept a steering message into a running turn (look for a `turn/steer` or similar
   method in `codex app-server --help` and the source), does Copilot's SDK accept a message into a
   running session, and does `opencode run` have anything similar? Likely UNKNOWN: say so.
6. **Cross-surface.** How does the routed stop reach a turn owned by another process? Can the same
   channel carry a steering message?
7. **Session and journal.** How is a queued user message represented so that history, the
   archive (`turn_id`) and recall treat it as an ordinary user turn when it eventually runs?
8. **Questions and approvals in a live turn.** How do the question tool and broker cards render on
   mobile and desktop while a turn is live, and how does an answer come back?
9. **Utility tier.** What is the cheapest reliable way to get a schema-validated JSON answer from the
   `utility` tier, and what are its failure modes (timeout, rate limit, invalid JSON)?
10. **Baselines.** `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, `scripts/eval_memory.py`,
    `scripts/eval_recall.py`. Record today's counts. The master plan says 692 passed; re-measure.

Write the answers into `docs/decisions/0040-live-steering-investigation.md` (check the highest
existing number first; the master plan says 0039 was the highest).

## 4. Design

### 4.1 Objects

```
SteerItem
  id            short id
  principal     who sent it (authenticated principal, never inferred from text)
  session       logical session id
  turn          the live turn id it arrived during (None if no live turn)
  source        surface: phone | desktop | tui | telegram
  text          the message (plus attachments by reference)
  ts, seq       from the live journal
  state         received | classified | queued | applied | asked | awaiting_approval
                | dropped | expired | done
  disposition   QUEUE | ADD | ADOPT | ASK | APPROVE | STOP
  reason        one line, shown to the user
  decided_by    rule | model | user | default
  in_reply_to   id of the ASK or APPROVE card this answers, if any
```

One `SteerInbox` per live turn (in memory, journaled for display), owned by the process that owns
the turn. A per-session FIFO `SteerQueue` holds QUEUE items. Both live in a new
`freeda_core/steer.py`. The classifier is `freeda_core/steer_classify.py`. Applying a decision to
a turn is `freeda_core/steer_apply.py`. Nothing here imports from UI code.

### 4.2 Ingress

1. A surface submits a message while a turn is live. It goes through the same authenticated entry
   as a normal send, then, instead of waiting on or colliding with `TURN_LOCK`, calls
   `steer.submit(principal, session, text, source)`.
2. Only the turn's own principal (or the owner) may steer it. A guest cannot steer an owner turn.
   A message from another surface of the same principal is routed to the turn's owner process over
   the same channel the routed stop uses.
3. Messages that arrive within `coalesce_ms` of each other (default 1500) are merged into one item.
4. Limits: `max_queue` (default 5) and `max_steers_per_turn` (default 8). Over the limit, the
   message is refused with a visible notice, never dropped silently.
5. If no turn is live, `submit` is not used and the normal path runs. This keeps the flag-off
   behaviour identical.

### 4.3 Classification

Two stages, cheapest first. The result is always advisory: the **disposition engine** (§4.4)
applies policy gates and may downgrade a decision.

**Stage 1, rules (synchronous, no model).**

- Explicit stop words (`stop`, `cancel`, `abort`, `never mind`) alone or as the whole message: STOP.
- Exact answer to an open ASK card for this turn: it is the answer (§4.6), not a new item.
- Explicit prefix commands for manual control: `/queue`, `/add`, `/redirect`. These skip stage 2.
- Redirect markers at the start (`actually`, `instead`, `forget that`, `wait`, `no,`): ADOPT candidate.
- Additive markers (`also`, `and also`, `one more thing`, `while you're at it`): ADD candidate.
- A message that is plainly about a different project, session or topic from the turn's recorded
  brief: QUEUE candidate.

**Stage 2, utility-tier model (only when stage 1 is not decisive).** Call with `tier="utility"`
and a hard timeout (`classify_timeout_ms`, default 2500). The prompt contains **only**:

- the steering text (truncated),
- the turn's original user request (truncated),
- a compact plan state: the last assistant sentence, the names of the last few tool calls, whether a
  `code_task` is running and its brief (truncated), and what has been changed so far (counts and
  paths, not contents).

It must **never** contain raw tool output, file contents or fetched text (prompt-injection
boundary: tool output is untrusted data and must not influence a security-relevant decision).
The model returns JSON, validated against this schema; anything else counts as a failure:

```json
{"disposition": "QUEUE|ADD|ADOPT|ASK|APPROVE|STOP",
 "confidence": 0.0,
 "reason": "one short sentence for the user",
 "question": "only for ASK, one short question",
 "conflicts_with_running_work": false}
```

Failure, timeout, invalid JSON, low confidence (below `min_confidence`, default 0.6): **QUEUE**.
QUEUE is the safe default because it changes nothing in the running work and loses nothing.

### 4.4 Disposition engine (policy gates)

Applied after classification, in order. Each gate can downgrade; none can upgrade to something
the user did not choose.

1. **Principal and scope.** Only the turn's principal. A guest's steering cannot touch owner work.
2. **Mode is never changed by steering.** A message implying a mode switch (for example from plan to
   work, or into code mode) becomes APPROVE ("switch to work mode?"), never an automatic switch.
3. **Side effects.** If the new direction needs a tool the turn's current grant does not allow, the
   decision becomes APPROVE through the broker. Steering text never widens a grant by itself.
4. **Taint.** If the running turn is tainted, ADD and ADOPT keep the taint (steering cannot launder
   it) and side-effect tools stay blocked. The user is told so. A user who wants a clean slate can
   send `/queue`, which starts a fresh, untainted turn after this one ends.
5. **Conflict with a running `code_task`.** `conflicts_with_running_work` true, or an overlap in
   paths with the task's brief: ASK, not ADOPT.
6. **Budget.** The cost cap and per-task limits still apply to whatever the steering triggers.
7. **No boundary available.** If no safe boundary can be reached within `boundary_wait_s`
   (default 30) for ADD/ADOPT, the item becomes QUEUE with a notice, never a surprise abort.
8. **Typed text is never an approval.** An approvals-broker card can only be answered on the card.

### 4.5 Applying each disposition

**QUEUE.** Append to the session's `SteerQueue`, emit `steer.queued` with the item's position. When
the current turn ends (done, failed, stopped), the next item starts automatically as an ordinary
turn from the same principal, through `assistant.ask`, so retrieval, ingestion and policy behave
normally. A restart drops the in-memory queue with a visible notice (decision record to confirm; do
not persist it silently).

**ADD.** At the next safe boundary (§5), deliver the text to the running turn as a user message
marked as a mid-turn update. The turn's plan is extended, not replaced. Record it in working memory
if the turn uses it. Emit `steer.applied`.

**ADOPT.** At the next safe boundary, end the current line of work with status `redirected`, then
immediately start a new turn whose input is the steering message plus a compact "work so far" note
(what finished, what was changed, what was abandoned). Work already done is kept. The note is
labeled data, and it carries the previous turn's taint flag. If a `code_task` is running, cancel it
through the existing path (adapter `cancel`, OpenCode server interrupt, Codex `turn/interrupt`,
Copilot `session.abort()`), keep its partial result, and mention the worktree path if one exists.

**ASK.** Emit a short question through the question tool or an inline card, and keep working on the
current direction in the meantime (`ask_blocks=false` by default). The answer re-enters as a
steering item with `in_reply_to`, and is classified again with the extra context. If no answer
arrives within `ask_ttl_s` (default 600), the original message is queued, never discarded.

**APPROVE.** Open an approvals-broker card describing what the new direction needs ("Redirect to X
and allow editing the config files?"). `ApprovalRequest.meta` carries the item id and the chain
label. On approve, proceed as ADD or ADOPT with exactly the approved addition. On deny, or the
300 s broker timeout, or no UI: downgrade to QUEUE and tell the user.

**STOP.** Call the existing abort path. Pending queue items are kept and shown, not run, until the
user decides (a stop must not immediately start the next queued turn).

### 4.6 Answers to ASK and APPROVE during a turn

When a turn has an open ASK, the next steering message from that principal is first tested as an
answer (stage 1). A message that clearly is not an answer is treated as a new item. Broker cards
are only answered through the broker.

### 4.7 Visibility and records

- Every item emits journal events through the existing live-turn channel:
  `steer.received`, `steer.decided` (disposition, reason, decided_by), `steer.applied`,
  `steer.queued`, `steer.asked`, `steer.dropped`. They carry `parent_call_id` when relevant.
  Existing consumers must ignore unknown event kinds (verify, and test that they do).
- The message is ingested as an ordinary user turn with a `turn_id` when it runs or is applied. A
  dropped or expired item is ingested with a note, so recall can find it and a forget cascades.
- Audit by id and counts only, never content: `steer_received`, `steer_decided`, `steer_applied`.
- Redaction applies as for any turn. Never log the classifier prompt contents.

## 5. Safe boundaries (the core technical question)

A boundary is a point where the running turn can accept new input without corrupting in-flight work.
ST0 decides which of these exist. Prefer them in this order:

**A. A runner hook.** If `interrupt_ctx` (or another hook) lets the loop pull pending messages
between iterations, use it. No change to PyClaw. This is the clean solution.

**B. Tool-result channel.** If no hook exists, deliver ADD text appended to the next tool result in a
clearly delimited block. Weakness: models may treat tool results as data. Use it only for ADD, never
for anything that should change policy, and note the weakness in the decision record.

**C. Abort and continue.** Use `abort_event` at an iteration boundary, keep the session's messages,
append the steering message, and start a new `run_agent` on the same `SessionManager`. This works
for ADD and ADOPT without a hook, but it loses any in-flight tool call, so it must wait for the
current tool to return (never kill a tool that has side effects, and never retry one).

Streaming without tools (plain chat): the boundary is the end of the current model response. If the
response is expected to be long, ADD and ADOPT may abort the stream, keep the partial text as an
assistant message marked `interrupted`, and continue as in C.

For `code_task` (native code mode): the orchestrator is blocked awaiting the worker, so a boundary
only exists after the task returns. ADD while a task runs is stored and delivered when it returns,
unless ST0 finds a worker that accepts steering natively (Codex turn steering, a Copilot session
message); if so, forward it behind a capability flag in `Capabilities`. ADOPT cancels the task
(§4.5).

## 6. Configuration

All defaults reproduce today's behaviour. Flag `FREEDA_STEER` (default `0`). In `freeda_tools.json`
(override `~/.freeda/tools.json`), a `steering` block:

```json
"steering": {
  "enabled": false,
  "coalesce_ms": 1500,
  "max_queue": 5,
  "max_steers_per_turn": 8,
  "classify": {"tier": "utility", "timeout_ms": 2500, "min_confidence": 0.6, "max_per_turn": 10},
  "boundary_wait_s": 30,
  "ask_ttl_s": 600,
  "ask_blocks": false,
  "default_disposition": "QUEUE",
  "manual_prefixes": true
}
```

With the flag off, a message during a live turn behaves exactly as today (verify byte for byte in a
regression test).

## 7. Phases

Each phase ships alone, behind `FREEDA_STEER`, and keeps the baselines green.

### ST1: inbox and queue (no model, no boundaries)

- `freeda_core/steer.py`: `SteerItem`, `SteerInbox`, `SteerQueue`, `submit()`, coalescing, limits,
  principal checks.
- Wire the bridge, workspace and TUI send paths to call `submit` when a turn is live, behind the flag.
- Disposition is QUEUE or STOP only. The queue drains automatically after the turn ends; STOP holds it.
- Journal events, audit rows, ingestion when an item runs.
- Tests: `tests/test_steer_queue.py`: order, coalescing, limits, principal check, guest cannot steer
  an owner turn, stop holds the queue, restart drops with notice, flag-off regression.

### ST2: manual disposition commands and boundary delivery

- Implement the boundary from ST0 (A, B or C). `/add` and `/redirect` work without any classifier.
- ADD: deliver at a boundary. ADOPT: end the line of work and start the new turn with the work-so-far note.
- Plain streaming turns: the interrupted-partial handling.
- Tests: ADD arrives between two tool calls and the next model call sees it; ADOPT keeps finished
  work and labels the note as data; a tool in flight is never killed by ADD or ADOPT; taint is kept
  on ADD and ADOPT; no boundary within `boundary_wait_s` falls back to QUEUE.

### ST3: classifier

- `steer_classify.py`: rules, then the utility-tier call with the schema and the §4.3 input boundary.
- Disposition engine gates (§4.4).
- Tests: a fake model with canned outputs; invalid JSON, timeout and low confidence all become QUEUE;
  a prompt-injection payload in the steering text or planted in tool output cannot produce an APPROVE
  bypass or a grant change; the classifier prompt never contains raw tool output (assert on the
  captured prompt).
- An eval, `scripts/eval_steering.py`: 40 or more labeled messages across the dispositions, run
  against the real utility model when available and a fake otherwise. Record accuracy per
  disposition and the false-ADOPT rate (the costly mistake).

### ST4: ASK and APPROVE

- ASK through the question tool or an inline card, answer re-entry with `in_reply_to`, TTL to QUEUE.
- APPROVE through the broker, with the exact addition in the card text, and downgrade to QUEUE on
  deny, timeout and no UI.
- Tests: a typed "yes" never approves a broker card; an ASK answer re-enters and is classified with
  context; TTL expiry queues the original; no-UI denies and queues.

### ST5: steering a running `code_task`

- ADD stored and delivered on return, or forwarded when the worker supports it. ADOPT cancels the
  task and reports the partial result and any worktree path.
- Conflicts (§4.4 gate 5) become ASK.
- Tests with the C1 fakes: cancel reaches the fake worker, partial result returned, worktree kept
  when changed, a conflicting message asks instead of redirecting.

### ST6: cross-surface and UI

- Route steering to the turn's owner process over the same channel as the routed stop.
- Composer stays enabled during a live turn. Show send modes (queue, add, redirect) and a small
  decision chip under the turn: queued (with position and cancel), added, redirected, asking,
  awaiting approval. Both mobile and desktop; mobile first, since the live-turns doc made it the
  proof of concept.
- Unknown event kinds must not break older app builds (verify).
- Tests for the server contract only; the UI gets a manual checklist in the decision record.

### ST7: tuning

- Use the eval and real usage to tune thresholds. Consider the hand-over of steering history to the
  self-development track as lessons, subject to its own approval rules. Do not build that here.

## 8. Test and acceptance summary

- Flag off: identical behaviour and unchanged baselines.
- A message sent during a live turn is never lost: for every disposition, including failures and
  timeouts, it ends up queued, applied, answered or visibly dropped.
- Steering never widens a grant, switches a mode, clears taint or approves a card by itself.
- The classifier sees no tool output, and its failure mode is QUEUE.
- Stop still aborts immediately and never starts the next queued item on its own.
- Only the turn's principal can steer; a guest never touches owner work.
- All items and decisions are audited by id and counts, ingested with a `turn_id`, and redacted.

## 9. Risks

| Risk | Mitigation |
| --- | --- |
| A wrong ADOPT throws away useful work | Default to QUEUE when unsure, keep finished work, report what was abandoned, track the false-ADOPT rate in the eval |
| Prompt injection steers the classifier | Input boundary (§4.3), advisory output, policy gates (§4.4), the fallback is always QUEUE |
| Steering used to launder taint | Taint is carried through ADD and ADOPT (§4.4 gate 4) |
| Boundary C kills a side-effecting tool | Wait for the tool to return; never abort a running tool |
| Lost messages on restart | Visible notice, never silent; persist later only if decided |
| Two processes own turns (desktop and bridge) | Routed delivery to the turn's owner (ST6); an item is never applied by a non-owner |
| Classifier cost and latency | Utility tier, hard timeout, per-turn cap, rules first |
| Older app builds choke on new events | Verify unknown-kind handling in ST0 and test it |

## 10. Working agreements

- Use `.venv/bin/python`. Tests: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`.
- Decisions go in `docs/decisions/` using its template. Number from the highest existing.
- After committing code the bridge loads, run `.venv/bin/python mobile_bridge.py --restart` and
  verify with `bridge.info` (`startedAt`/`uptime`; the PID does not change). Also restart the desktop
  workspace process and verify it. If a restart would cut a streaming turn, queue it.
- Leave the pre-existing untracked files alone (`freeda-cli/build/`, `scripts/probe_models.py`,
  `probe_models.json`). `probe_models.json` contains account emails and key prefixes: never commit it.
- Another process may edit the same files while you work (it happened in C2). Check `git status`
  and recent changes before large edits, and say in the report if you saw concurrent edits.

## 11. Report format for every phase

1. Files changed. 2. Test counts versus the recorded baseline. 3. Eval numbers (ST3 onward).
4. Any behaviour difference with `FREEDA_STEER=0`. 5. Anything marked UNKNOWN and what you checked.
6. Which boundary option (A, B or C) is in use and why. 7. The commit and the restart verification.
