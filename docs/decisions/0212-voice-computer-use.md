# 0212: Voice-triggered computer use needs no intent classifier (v1)

- Date: 2026-12-16
- Status: confirmed
- Source: the owner's request to make voice-triggered computer use seamless; pairs
  with decision 0211.

## Question

Does a voice turn need a separate intent classifier to reach computer-use tools?

## Finding

- A phone voice turn already gets tools: `audio.transcribe` →
  `chat.send` → `run_turn` (`mobile_bridge.py:2001`, `:2214`, `:2058`), and
  `modes_for("voice")` = `{"chat","voice"}` (`mobile_bridge.py:372`) so
  `context.combined_tools` unions the two lists (65 names); `use_tools` defaults
  True (`local_qwen_client.py:1040`). The set includes `exec`, `app`, `media`,
  `email` — but **no** `browser`/`computer_use`/`pyautogui`.
- So the seam is not "voice lacks tools"; it is (a) no GUI action surface, (b)
  side effects without a card (app control, `exec` default), (c) latency/verbosity
  for short spoken commands, and (d) taint from screen content.

## Consequence

- **No new classifier for v1** — the model already selects tools in-turn. Add a
  cheap fast router for "open…/message…" verbs only if measured latency hurts
  (DC3).
- The capability and the gate live in one `desktop_control` tool (decision 0211):
  owner-only, dry-run default, every call approved; screen/OCR/Valen output is
  untrusted → propose, never commit; abort reuses `skydive_stop` + `live_turn`.
- Highest decision was 0211.