# 0213: Vision tool + Sentry mode — r2 grounding

- Date: 2026-12-16
- Status: confirmed
- Source: a second agent brief (`vision_tools.py` plus a new `sentry_tools.py`) the
  owner asked to ground into a unified plan (extended `docs/VISION_TOOL_PLAN.md` r2).

## Question

Does the second brief match the code, and how should the camera tool and the new
Sentry mode be unified into one plan?

## Finding

- **The camera half re-derives an existing, already-corrected plan.**
  `docs/VISION_TOOL_PLAN.md` r1 (2026-12-05) already specifies
  `request_mobile_camera` and already lists the brief's errors — the
  `approvals` tuple bug, import-time storage, hand-built vision content vs
  `achat(tier="vision")`, `attachments.stage` for uploads, the cross-process
  handoff, the phone gateway's named-event list, and the missing `expo-camera`.
- **The Sentry half is new and has concrete mismatches:**
  - `approvals.request_approval(options=[("approve", …), ("deny", …)])` is wrong
    (`options` is `list[dict]`; the buttons are `approve_label`/`deny_label`).
  - `recent_notices.emit` takes a **list of rows** (`recent_notices.py:257`), not a
    string.
  - `mobile_bridge.push_event` only broadcasts to phones (`mobile_bridge.py:404`);
    there is **no in-process pub/sub**, so the brief's `on_sentry_trigger`
    listener is unconnected — the wake path must be a notice (and optionally a
    queued prompt).
  - The `SentryLoop` + module-global works only in the **bridge process**;
    `arm_sentry`/`disarm_sentry` are side-effect tools and are not in
    `SIDE_EFFECT_PATTERNS` (`freeda_core/policy.py:33`).
  - `cv2`/`PIL`/`numpy`/`torch` are installed, **`ultralytics` is not**; the brief
    uses `cv2.VideoCapture(0)` (Mac webcam) while the earlier Sentry note proposed
    **screen** capture (`mss`). Laya (`henilchopada/laya-v`) is **UNKNOWN**.
- **Invariants that apply:** arming may raise one card; a trigger is background work
  and must **not** (`AGENTS.md` §7). Frames are outside content → tainted → propose
  only.

## Consequence

- `docs/VISION_TOOL_PLAN.md` is extended to **r2** ("Vision tool and Sentry mode")
  rather than duplicated: the r1 camera plan is kept, and a new §12–§12.6 adds the
  Sentry track (`SEN0`–`SEN3`), flags (`FREEDA_SENTRY`, `FREEDA_SENTRY_DETECT`,
  `FREEDA_SENTRY_CONFIRM`, default off), the watch/wake architecture, and owner
  decisions `DSn1`–`DSn6`.
- **No code changed.** Camera work stays `VIS0`–`VIS4`; Sentry is new and gated.
- Highest decision was 0212.