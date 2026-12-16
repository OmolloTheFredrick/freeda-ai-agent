# 0200: Keep AK5 human verdict outside Freeda's worker integration

- Date: 2026-12-16
- Status: accepted
- Source: AK5 plan r2 on `docs/ak5-pm-plan`; repository code checked at `df32ce7`;
  implementation review on `feat/task-planner-enhancements`.

## Question

Can an approval card from Freeda's `approvals` broker safely run AK5's
human-only verdict while Freeda is authenticated only as an AK5 worker?

## Finding

- The plan requires Freeda never to hold AK5's `human` role and says the
  `task_planner` integration must not expose the human verdict.
- `approvals.request_approval` returns a local human decision
  (`approvals.py:337`); it does not supply a separate AK5 human credential.
- AK5 credentials are owned by AK5 and must not be copied into Freeda's state.
- `command -v ak5` returned no executable in the current environment, so live
  AK5 role and CLI behavior could not be checked here.

## Consequence

Implement AK5 worker verbs and the read-only Home / daily briefing surfaces
behind `FREEDA_AK5`; do not implement an approval-card action that attempts the
human verdict. Keep AK4 deferred until AK5 provides a supported, auditable way
for a human's approval to authorize that verdict without granting Freeda the
human role or storing human credentials in Freeda.
