# 0128: Mobile chat recovery and question cards

- Date: 2026-11-30
- Status: accepted
- Source: mobile screenshots and code inspection

## Question
Why did a mobile code turn fail while recording prompt details, why was
recovery status difficult to refresh, and how should approval and question
cards behave on a phone?

## Finding
The committed `code_backend.append_turn` signature accepts `tools`, `model`,
`ts`, `reasoning`, and `blocks`, but not `prompt_details`. The working tree had
an uncommitted signature extension and `set_prompt_details` helper, while the
OpenCode adapter passed `prompt_details` directly to `append_turn`. This
explains the screenshot's `TypeError` and means a bridge running the committed
version can fail even while the source checkout appears fixed.

`mobile_bridge.py` already resolves `approval.resolve` against the in-process
broker and approval relay, both of which accept structured `answers`, but the
mobile request omitted them. The mobile `Approval` type and card also did not
render `ApprovalRequest.fields`, so OpenCode's structured questions had no
working answer path on mobile.

The mobile recovery card called `chat.live` without its adopted turn's journal
session and swallowed refresh errors into a separate status line. A refresh tap
therefore had no clear result inside the card and could query the wrong
conversation after a session change. A locally created turn has no journal id
until the bridge snapshot arrives, so it must let the bridge resolve the
current mode's session rather than using a chat-list filename.

## Consequence
Append OpenCode user turns without optional prompt metadata arguments, then
attach the captured disclosure through `set_prompt_details` when the backend
provides it. This keeps older bridge/backend combinations from failing the
turn while retaining prompt capture on updated code.

Refresh an adopted turn with its session id, let local turns use the bridge's
mode-based session lookup, update the matching local snapshot, and show success,
empty-state, and failure feedback inside the recovery card.

Render approval fields in a scrollable mobile card. Support typed answers and
single/multiple choice values, require mandatory fields before submitting, send
answers through the existing broker or relay, and keep the card open with an
inline error if delivery fails. Use the improved workspace's blue glass tones
and the existing expandable turn hierarchy for mobile chat.
