# Vision tool and Sentry mode: implementation plan

- Status: **planned** (draft for owner review; nothing here is built yet)
- Date / revision: 2026-12-16, r2 (r1: 2026-12-05)
- Owner: Fred
- Basis r2: a second agent brief — the same `request_mobile_camera` tool written as
  `vision_tools.py`, **plus a new Sentry mode** (`sentry_tools.py`: an armed
  YOLO + "Laya" background loop that wakes Freeda on a condition). Grounded against
  the tree on `feat/ihsan-demo` (2026-12-16) and reconciled with this document's r1.
- Basis r1: the owner's `vision_tools.py` brief (a `request_mobile_camera` tool that
  asks the connected phone to open its camera, waits for the upload, and answers
  about the image), checked against the working tree at commit `c98756a`
  (`feat/unified-ui-ux-improvements`).
- Companion documents: root `AGENTS.md` (working rules, invariants §7, tests §8),
  `docs/AGENTS.md` (document rules), `docs/TOOLS.md` (tool registry),
  `docs/decisions/` (r2 record: **0213**), `docs/CHANGELOG.md`,
  `docs/IMPLEMENTATION_PLAN.md`, `docs/CAREER_AGENT_PLAN.md` (the model for this
  file's shape).
- Authority: none over other documents. Where this plan and the code disagree,
  the code wins; record the finding in `docs/decisions/` and mark the deviation
  here.

## 0. How to use this plan (for the coding agent)

1. Read root `AGENTS.md` first. Its rules win over this file.
2. Do the phases in order. Each phase is one commit (or a small series), tests
   green against your own baseline, and an `IMPLEMENTATION_PLAN.md` entry.
3. Every "verified" claim below has a `file:line` hint from `c98756a`. **Line
   numbers drift: re-grep before you rely on one.**
4. Stop and ask the owner at each **Owner decision** marker if it is not
   answered in §9.
5. The brief names the assistant **Cora** in places. The assistant is **Freeda**
   (root `AGENTS.md` §9); use Freeda everywhere.

## 1. Goal

Freeda can ask the owner's phone to open its camera, take a photo, and answer a
question about what it sees ("what is this document?", "look at this error").
The capture is explicitly requested (a card), the phone is the camera, and the
image never becomes memory.

### Non-goals

- No covert or background capture: a card in an interactive turn precedes every
  camera open, and no job opens the camera.
- Not a surveillance or streaming feature; photos first, video later.
- No new dependency on an external object-detection service; YOLO/Laya-style
  post-processing are later, flagged phases (like Playwright in the career plan).
- Not exposed to a non-owner principal.
- No raw base64 of the capture written into the transcript or memory.

## 2. What already exists (verified at `c98756a`)

| Need | What is there | Evidence |
| --- | --- | --- |
| Tool base class | `BaseTool` from `pyclaw.agents.tools.file_tools`; `ToolResult` from `pyclaw.agents.types`; `async def execute(self, call_id, arguments) -> ToolResult` | `media_control_tool.py:13-14`, `:110`; `docs/TOOLS.md` §1 |
| Registration | One ordered list in `agent.py`; `ordered.extend([... MediaControlTool(), ...])`; a gated example `if app_tools.enabled(): ordered.append(app_tools.AppTool())` | `agent.py:32`, `:203`, `:215` |
| Mode gating | `freeda_tools.json` `modes` + `context.py`; `work`/`terminal` = all, `chat`/`plan`/`research` explicit, `code` = `[]` | `context.py`; `freeda_tools.json` |
| Approvals | `approvals.request_approval(*, title, message, code, meta, question, approve_label, deny_label, kind, options, fields, timeout) -> ApprovalDecision` (`.approved`, `.option`, `.answers`); `options` is a list of `{"id","label"}`; denies with source `no-ui` when no sink/TTY | `approvals.py:337-367`; `docs/TOOLS.md` §1.4 |
| Phone event push | `mobile_bridge.push_event(name, data)` broadcasts `{"type":"event","name",…}` to every phone, from any thread | `mobile_bridge.py:381-386` |
| Phone file upload | The `chat` request stages phone files with `_stage_phone_files(params["attachments"])` → `attachments.stage(name, data_b64, mime)` | `mobile_bridge.py:1266-1273`, `:2117-2121`; `attachments.py:83` |
| Vision model path | `<attachments>` in the prompt becomes image parts: `_vision_prompt` → `attachments.image_parts`; there is a **`vision` tier** | `local_qwen_client.py:458`, `:477`; `attachments.py:130`, `:187`; `brains.py:78`; `freeda_core/models.py:46`, `:59` |
| Headless/async model call | `LocalLMClient.chat(...)` **raises if called from the agent loop**; use `await client.achat(...)` | `local_qwen_client.py:3377-3379`, `:3298` |
| State root | `freeda_core.paths.home()` = `$FREEDA_HOME` or `~/.freeda` | `freeda_core/paths.py` |
| Daily/flag precedent | `freeda_core/reflection.py` (`maybe_run`, flag, per-principal dir 0600) | `freeda_core/reflection.py` |
| Taint | Network/MCP use sets taint; tainted candidates are proposed, never active | `code_task_tools.py`; `freeda_core/mem.py` |
| Mobile socket | The phone gateway routes **named** events (`approval`, `approval_closed`, `bridge_restarting`, `modes`, `media`) to its push stream and drops the rest | `freeda-mobile/expo-freda-mobile/src/lib/gateway.ts:477-508`, `:354`, `:370` |

### Where the brief does not match the code

These are corrections the coding agent must follow. Record each in the VIS0
decision (**0149**).

1. **Name.** "Cora" → **Freeda**.
2. **Storage.** Do not create `Path.home()/".freeda"/"vision"` at import. Use
   `freeda_core.paths.home()/principals/owner/vision/`, `0700` dirs and `0600`
   files, created lazily (no import-time side effect), as `reflection.py` does.
3. **Approval call.** `request_approval` does not take an
   `options=[("approve", …), ("deny", …)]` tuple list. Use
   `approve_label`/`deny_label` for the two buttons and `options` only for extra
   choices, each a `{"id","label"}` dict. The result is `ApprovalDecision`, and a
   card is only raised in an interactive turn (root `AGENTS.md` §7).
4. **Model call.** Do not hand-build `{"type":"image_url", …base64…}` content
   and call `LocalLMClient().chat(...)`: that raises from the agent loop, and it
   bypasses the existing vision path. Stage the capture as an attachment, put
   its `<attachments>` block in the prompt, and call
   `await client.achat(messages, tier="vision", use_tools=False)`.
5. **Upload path.** Do not add a bespoke base64 writer. Reuse
   `attachments.stage` (the same path the phone's existing uploads use) so there
   is one place that stores phone media.
6. **Process handoff.** The brief's module-global `threading.Event` +
   `_last_capture_path` only works when the tool runs in the same process as the
   WebSocket handler (a **bridge** turn). A desktop turn runs the agent inside
   `workspace.py` — a different process — so the Event would never be set. Scope
   the tool to phone-surface turns, or move the handoff to a file the bridge
   writes and the tool polls. Settle in VIS0.
7. **Phone push name.** `push_event` is real, but the phone's gateway drops
   unknown event names. A new `camera_request` event must be added to
   `gateway.ts`'s named list and surfaced on `pushListeners` before the app can
   react.
8. **Mobile dependency.** `expo-camera` is **not** in
   `freeda-mobile/expo-freda-mobile/package.json`. Adding it needs
   `npx expo install expo-camera` and, per `freeda-mobile/.../AGENTS.md`, a
   versioned-docs check and a development build.
9. **Frame size.** `MAX_FRAME_BYTES = 4 * attachments.MAX_STAGE_BYTES`
   (`mobile_bridge.py:98`). A base64 **video** over one WebSocket frame will
   exceed it; scope to photos first, then chunk or stream for video.
10. **Taint.** A camera capture is outside content: mark the turn tainted and
    never commit it to memory (root `AGENTS.md` §7). The brief omits taint.
11. **Import-time work.** Do not import `approvals`/`mobile_bridge` at module
    import; do it lazily in `execute`, like `media_control_tool` does.

## 3. Architecture

```
interactive turn (owner; work or chat, phone surface)
   └─ request_mobile_camera(mode="photo", camera="back")
        ├─ approvals.request_approval(kind="vision_capture")  → card
        ├─ mobile_bridge.push_event("camera_request", {mode, camera})
        ├─ wait for the capture (bridge writes staged attachment; tool polls)
        └─ achat(tier="vision", <attachments> block) → answer text

mobile_bridge
   ├─ push_event("camera_request", …)                (exists)
   └─ stage the uploaded capture via attachments.stage (reuse)

freeda-mobile
   ├─ gateway.ts: route the `camera_request` event to pushListeners
   └─ CameraScreen (expo-camera): capture → send as an attachment
```

New/changed pieces:

- `vision_tools.py` (repo root, beside `media_control_tool.py`): the
  `request_mobile_camera` tool, the storage helpers, and the isolated
  `_process_capture` post-processing seam.
- `mobile_bridge.py`: a `camera_request` push (exists) and a capture ingest that
  reuses `attachments.stage`.
- `freeda-mobile/.../src/lib/gateway.ts` and a camera screen.
- `agent.py` registration behind `FREEDA_VISION`.

Later, isolated behind their own decisions: `_process_capture` swapping the raw
vision model for YOLO box detection or Laya UI parsing.

## 4. Data layout

Under `freeda_core.paths.home()/principals/owner/vision/`, `0700` dirs, `0600`
files:

```
vision/
  captures/YYMMDD-HHMMSS-<nonce>.jpg   the phone's upload (attachment-staged)
  last.json                            the newest capture handoff (path, mode, at)
```

Cascades with forget: a `vision` forget action removes `vision/` entirely.

## 5. Flags and modes

| Flag | Default | Effect |
| --- | --- | --- |
| `FREEDA_VISION` | `0` | Master switch. Off → the tool is not registered and no files are touched. |
| `FREEDA_VISION_MODE` | `photo` | `photo` (ship) or `video` (later phase). |
| `FREEDA_VISION_TIMEOUT` | `60` | Seconds to wait for the phone's capture. |

Confirm each name is unused (`grep -rn FREEDA_VISION`) before adding it.

**Modes.** The tool appears in `work` automatically. Add it to `chat` if the orb
should reach it; do **not** add it to `code` (no PyClaw tools) or `research`.

## 6. Tool surface

| Tool | Args | Side effect | Gate |
| --- | --- | --- | --- |
| `request_mobile_camera` | `mode` (`photo`\|`video`, default `photo`), `camera` (`back`\|`front`, default `back`) | opens the phone camera; stages one capture | `FREEDA_VISION`; owner only; **approval card** first; refuses off a phone surface or in an unattended/tainted-only context |

Returns: the vision model's short description for `photo`; for `video`, the
saved path with analysis deferred (until the video phase). Untrusted: the image
is fenced/labelled, taints the turn, and never reaches memory.

## 7. Taint and privacy

- The capture is outside content. Mark the turn tainted with the same call code
  tasks use, and never let the image or its description become active memory.
- The image is stored `0600` under the owner's principal tree; `forget` removes
  it. No base64 in the transcript (use the `_text_only_transcript` pattern that
  keeps the path, not the bytes — `local_qwen_client.py:471`).
- The tool refuses when the current principal is not the owner.

## 8. Phases

Track IDs `VIS0`–`VIS4` are **proposed** (owner decision DV1); `docs/AGENTS.md`
§2 says not to invent ID schemes, so they need approval like the career track's
`CA*`.

### VIS0 — Pre-checks and decisions (read-only)

- Record a baseline: `PYTHONPATH=. .venv/bin/python -m pytest tests/ -q`, and the
  two evals.
- Settle every **UNKNOWN**: where a phone-turn tool runs vs the desktop turn
  (deviation 6); the exact taint call; whether `achat` accepts an attachments
  prompt with `tier="vision"`; a sensible photo size under `MAX_FRAME_BYTES`; and
  the phone's event push surface (§3).
- Write decision **0149** (the corrections above plus the answers) and add
  `docs/TOOLS.md` entries with `status: planned`.
- No code.

### VIS1 — The tool, storage, approval (no camera yet)

- Build `vision_tools.py` (storage + `request_mobile_camera`), register it behind
  `freeda_core`-style `enabled()`, add `freeda_tools.json` metadata.
- Tests: flag off → not registered; storage is 0600/0700; a denied card opens
  nothing; a non-owner is refused; the wait times out cleanly with a scripted
  fake (no real phone).

### VIS2 — The bridge capture path

- Reuse `attachments.stage`; write `last.json`; add the `camera_request` push
  (exists) and the ingest.
- Tests: a staged capture produces the handoff file; the tool picks it up;
  `MAX_FRAME_BYTES` rejects an oversized frame with a clear error; nothing is
  written when the flag is off.

### VIS3 — The vision answer

- Attach the capture and call `achat(tier="vision", use_tools=False)`; return the
  description; taint the turn; keep bytes out of the transcript.
- Tests: a fake model returns a description; an image never appears in the
  transcript or memory; an invalid/oversized image is reported, not retried.

### VIS4 — Mobile camera screen

- `npx expo install expo-camera`; route `camera_request` in `gateway.ts`; add the
  capture screen; send the photo as an attachment.
- Tests: the gateway routes the named event; a unit test for the send payload.
- One live UI pass, announced in the turn, then restart and verify both
  processes.

Each phase ends with: an `IMPLEMENTATION_PLAN.md` entry; a `CHANGELOG.md` entry;
the `TOOLS.md` status updated; decision records for any choice; and both
processes restarted and verified, per root `AGENTS.md` §11.

## 9. Owner decisions (answer before the phase that needs them)

| ID | Question | Proposed default |
| --- | --- | --- |
| DV1 | Approve the track IDs `VIS0`–`VIS4`? | Yes |
| DV2 | Photos first, video later? | Yes, photos first |
| DV3 | Handoff: tool only on phone-surface turns, or a shared file the desktop polls too? | Phone-surface only (simplest correct) |
| DV4 | Which provider/model backs the `vision` tier? | Owner sets it with `freeda brain`; plan only assumes the tier exists |
| DV5 | YOLO / Laya post-processing now or later? | Later, behind their own decisions |
| DV6 | Capture retention | Delete after 7 days unless the owner keeps it |

## 10. Safety checklist (reviewer)

- [ ] With `FREEDA_VISION` off, nothing is registered and no files are created.
      Regression test exists.
- [ ] Every camera open is preceded by an approval card; no job opens the camera.
- [ ] The capture is tainted and never reaches memory as active.
- [ ] No base64 of the capture is stored in the transcript.
- [ ] A non-owner path cannot reach `vision/` or the camera.
- [ ] Tests never open a camera, touch a real phone, or call a model.

## 11. Acceptance

The owner can:
1. Ask Freeda to look at something; approve the card.
2. See the phone open its camera, take a photo, and Freeda answer about it.
3. See that the capture is stored privately and appears in no memory.
4. Turn `FREEDA_VISION` off and see the previous behaviour unchanged.

## 12. Sentry mode (added r2, 2026-12-16)

A background watcher that arms on the owner's say-so and pushes a notice when a
condition is met — "watch the door", "tell me if someone comes in". Two-tier:
a cheap detector runs continuously; a typed-question model confirms only when the
detector fires.

### 12.1 Where the sentry brief does not match the code

1. **Approval call.** Same tuple bug as §2: `options` is a list of
   `{"id","label"}` dicts; the two buttons are `approve_label`/`deny_label`.
2. **Notice API.** `recent_notices.emit` takes a **list of rows**, not a string
   (`recent_notices.py:257`); the brief's `emit(f"…")` is wrong.
3. **No local wake hook.** `mobile_bridge.push_event` only **broadcasts to phones**
   (`mobile_bridge.py:404`); there is no in-process pub/sub, so the brief's
   `on_sentry_trigger` is not wired to anything. The wake path has to be defined:
   push a **notice** (and, if wanted, a queued prompt) — not a listener.
4. **Process.** The loop only works where the bridge lives; a desktop turn runs in
   `workspace.py`. Sentry must run **in the bridge process** (or a dedicated
   watcher), not inside a tool instance.
5. **Libraries.** `cv2`, `PIL`, `numpy`, `torch` are installed; **`ultralytics`
   is not**. Laya (`henilchopada/laya-v`) is **UNKNOWN** (not verified).
6. **Policy.** `arm_sentry`/`disarm_sentry` are side-effect tools and must be added
   to `SIDE_EFFECT_PATTERNS` (`freeda_core/policy.py:33`). Arming is the **only**
   card; a trigger never opens one (root `AGENTS.md` §7: jobs propose, they do not
   ask).
7. **Camera vs screen.** The brief uses `cv2.VideoCapture(0)` — the **Mac webcam**.
   The earlier "Sentry architecture" note proposed **screen** capture (`mss`) with
   `pyautogui`. These are two different targets; pick one (see §14).
8. **Taint + retention.** Frames are outside content → the turn is tainted and the
   frame never becomes memory; store `0600` under the owner tree and expire it.

### 12.2 Architecture

```
owner: "watch for a person"
  └─ arm_sentry(target=…, question=…)        [approval card — the only card]
        └─ bridge process: watcher thread
             ├─ detector (YOLO; cheap, ~2 fps)   ← flag FREEDA_SENTRY_DETECT
             ├─ confirm (Laya typed question)    ← later decision
             └─ on trigger → save frame 0600 → push a NOTICE (no card)
```

### 12.3 Flags

| Flag | Default | Effect |
| --- | --- | --- |
| `FREEDA_SENTRY` | `0` | Master switch. Off → no tool, no thread, no files. |
| `FREEDA_SENTRY_DETECT` | `0` | Enable the YOLO detector (needs `ultralytics`). |
| `FREEDA_SENTRY_CONFIRM` | `0` | Enable the Laya-style typed-question confirm (later). |

### 12.4 Phases (proposed track `SEN0`–`SEN3`)

- **SEN0 — Pre-checks (read-only).** Decide the target (screen vs webcam, §14),
  confirm library availability and the wake path, record a test baseline, and
  write the decision. No code.
- **SEN1 — Arm/disarm + watcher skeleton.** `sentry` tools (`arm_sentry`,
  `disarm_sentry`, `sentry_status`), owner-only, behind `FREEDA_SENTRY`, arming
  gated by a card; a bridge-process watcher that (with a **scripted fake detector**)
  pushes a **notice** on trigger. Tests: flag off ⇒ nothing; arm requires a card;
  triggers never open cards; a cooldown suppresses repeats.
- **SEN2 — Detector.** YOLO behind `FREEDA_SENTRY_DETECT` (`ultralytics`) with a
  class allowlist, a frame-rate cap, and a stop event. Tests use recorded/synthetic
  frames; no live camera in tests.
- **SEN3 — Evidence + wake UX.** Save the frame `0600` under
  `principals/owner/vision/sentry/`, push the notice (and optionally queue a
  prompt), apply retention, and taint. One live UI pass, announced, then stopped.

### 12.5 Sentry decisions (owner)

| ID | Question | Proposed default |
| --- | --- | --- |
| DSn1 | Sentry target: the **screen** (`mss`) or the **Mac webcam** (`cv2`)? | Screen (matches the earlier note); webcam as a later mode |
| DSn2 | Approve track IDs `SEN0`–`SEN3`? | Yes |
| DSn3 | YOLO model + class allowlist | `yolov8n.pt`, class `person` |
| DSn4 | Laya typed-question confirm now or later? | Later, own decision |
| DSn5 | Trigger action: notice only, or also queue a prompt? | Notice only first |
| DSn6 | Retention for trigger frames | Delete after 7 days |

### 12.6 Sentry safety checklist

- [ ] `FREEDA_SENTRY` off ⇒ no tool registered, no thread, no files (regression).
- [ ] Arming is the only approval card; triggers push a notice, never a card.
- [ ] A non-owner cannot arm, read frames, or reach `sentry/`.
- [ ] Frames are tainted, `0600`, and never become active memory.
- [ ] A single owner-visible indication shows when the watcher is armed.
