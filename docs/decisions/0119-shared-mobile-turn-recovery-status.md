# 0119: shared mobile turn recovery status

- Date: 2026-11-29
- Status: accepted
- Source: turn failure recovery plan, decisions 0116–0118

## Question

How should mobile and all conversation modes present terminal failures while
the code and provider drivers cannot confirm their full cleanup?

## Finding

Every mobile mode reaches the canonical `live_turn` snapshot. A terminal error
means the local request handler returned, but does not prove that the remote
request or an external tool side effect stopped. The previous mobile send path
also finalized every outcome as `complete`, obscuring failures.

## Consequence

When `FREEDA_TURN_RECOVERY_UI=1`, add the same sanitized status card to desktop
and mobile error turns for chat, plan, work, research, review, voice, guest and
code. Mobile errors remain terminal `error` states. Record only the narrow
acknowledgement `local_request_handler: exited`, while `cleanup` remains
`unknown` and Retry/Continue remain unavailable. The flag stays off by default.
