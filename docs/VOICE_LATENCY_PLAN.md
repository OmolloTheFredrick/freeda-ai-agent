# Voice pipeline latency: implementation plan

- Status: **planned** (draft for owner review; nothing here is built yet)
- Date / revision: 2026-12-16, r1
- Owner: Fred
- Basis: two briefs on the same problem, grounded against the tree on
  `feat/ihsan-demo` at commit `844302f` (2026-12-16). Brief A was the owner's
  original question (a slow first use, a listening-duration limit, and slow
  transcription, "as seamless as Skydive"). Brief B was a second agent's ordered
  seven-step latency plan. Every claim below was re-checked against the code; §4
  records where the two briefs were right and where they needed care.
- Companion documents: root `AGENTS.md` (working rules, invariants §7, tests §8),
  `docs/AGENTS.md` (document rules), `docs/VOICE_FINGERPRINT_PLAN.md` (VAD +
  speaker embedding — it wants the *same* ASR worker this plan warms),
  `docs/DESKTOP_CONTROL_PLAN.md` (DC3 voice polish), `docs/decisions/` (record
  **0214**), `docs/CHANGELOG.md`.
- Authority: none over other documents. Where this plan and the code disagree,
  the code wins; record the finding in `docs/decisions/` and mark the deviation
  here.

## 0. How to use this plan (for the coding agent)

1. Read root `AGENTS.md` first. Its rules win over this file.
2. Do the phases in order. Each phase is one commit (or a small series), tests
   green against your own baseline, a decision record, and a `docs/CHANGELOG.md`
   entry.
3. Every "verified" claim below carries a `file:line` hint from `844302f`. **Line
   numbers drift: re-grep before you rely on one.** Name the symbol, not just the
   line.
4. Stop and ask the owner at each **Owner decision** (`DVn`) that §9 has not
   answered.
5. This is a latency plan, not a feature plan. Prefer the smallest change that
   removes a measured delay; do not add a new engine, model or vendor.

## 1. Goal

Cut the perceived latency and awkwardness of the voice loop so a spoken turn
feels immediate: the recording stops near when the owner stops talking, the
transcript returns fast, and the reply starts being spoken while it is still
being written.

### Non-goals

- No new model, engine or vendor. Reuse Kokoro (TTS) and Whisper (STT).
- No always-on listening, no wake word, no background or covert capture.
- Not a redesign of the computer-use loop (`docs/DESKTOP_CONTROL_PLAN.md`) or the
  camera tool (`docs/VISION_TOOL_PLAN.md`).
- No change to *what* is transcribed, spoken or retained. This plan touches
  timing only; no new memory, no new logging of content.

## 2. What already exists (verified at `844302f`)

| Need | What is there | Evidence |
| --- | --- | --- |
| Desktop TTS (Kokoro, MLX) | `B._speak_kokoro` builds the model once per process and synthesises to a WAV, then `afplay` | `assistant.py:568` (`B._kokoro_model`), `:584` (`_speak_kokoro`), `:596` (`chunks[0]`), `:601` (`afplay`) |
| TTS dispatch + engine flags | `B.sk` reads `FREEDA_TTS`, `FREEDA_TTS_ENGINE` (`kokoro` default; `fish`, `pyttsx3`) | `assistant.py:627-641` |
| Speech side-thread | `B.si` runs `sk` on a thread, joins with a timeout, pads a sleep, then clears busy | `assistant.py:643-655` |
| Streaming model events | `B.ev` receives `text`/`reasoning`/`tool_*` events; it **discards the `text` payload** | `assistant.py:387-403`, `:397-398` |
| Incremental text is available | OpenCode backend emits **deltas**: `emit("text", text=payload)`; direct client emits `emit("text", text=visible)` where `answer += visible` | `freeda_core/coding_agents/opencode.py:353`; `local_qwen_client.py:2429-2430` |
| Desktop dictation | `OrbApi.transcribe_audio` spawns `dictate.py` **per press**; guarded by a process-global `DL` lock | `assistant.py:685-706` |
| Desktop dictation worker | Records a fixed 5 s, then imports `mlx_whisper` **cold** and transcribes `large-v3-turbo` | `dictate.py:15` (`sd.rec(5.0*sr)`), `:24` (`import mlx_whisper`), `:26-28` |
| Phone STT | `transcribe_mobile_audio` decodes base64, writes a temp file, and runs the ASR worker **under one lock, one process per utterance** | `mobile_bridge.py:2001` (`transcribe_mobile_audio`), `:1963` (`ASR_LOCK`), `:2020-2027` |
| Phone ASR worker | Tries `faster-whisper` first and **loads the model on every call** (`small`, CPU, int8); `mlx_whisper` is only a fallback | `transcribe_mobile.py:15-26` (`transcribe_with_faster_whisper`, `:18` model, `:19` `WhisperModel(...)`), `:29-37` |
| ASR interpreter choice | `_find_asr_python` probes candidates once and caches the path | `mobile_bridge.py:1967-1998` |
| Phone recorder | `expo-audio` `useAudioRecorder(RecordingPresets.HIGH_QUALITY)`; a fixed 5 s `setTimeout` forces `finishRecording` | `freeda-mobile/expo-freda-mobile/src/app/index.tsx:1426`, `:2117` (`finishRecording`), `:2165` (`beginRecording`), `:2190-2193` |
| Phone upload | The whole file is read to base64 **after** the recording stops, then `gateway.transcribe(audio, 'm4a')` | `index.tsx:2138`, `:2142` |
| `expo-audio` silence/stream primitives | `RecordingOptions.isMeteringEnabled` + `RecordingStatus.metering`; `useAudioStream` with `AudioStreamOptions.onBuffer` (real-time PCM, default `float32`, 48 kHz, mono) | installed `expo-audio@58.0.12` types: `node_modules/expo-audio/build/Audio.types.d.ts:311`, `:409-411`; `AudioStream.types.d.ts`; confirmed in the SDK docs (`/sdk/audio`) |

## 3. The problem, grounded

### 3.1 Phone path — a hard 5 s cap and a cold model per utterance

- The recording always runs 5 s and is force-finished by a timer
  (`index.tsx:2190-2193`). There is no voice-activity detection on either side at
  record time: the phone cannot stop early, and the server only sees audio after
  it stops (`index.tsx:2138`, `:2142`).
- Each utterance runs a **fresh** worker process (`mobile_bridge.py:2020-2027`)
  which **reloads** `faster-whisper` `small` on CPU into a new interpreter
  (`transcribe_mobile.py:19`). That is the "slow transcription" and part of the
  "slow first use". `_find_asr_python` caches only the *interpreter path*
  (`mobile_bridge.py:1967-1998`), not a loaded model.
- The desktop path is inconsistent with the phone: `dictate.py` uses
  `mlx_whisper` `large-v3-turbo` (GPU) (`dictate.py:26-28`), the phone falls back
  to it only if `faster-whisper` is absent (`transcribe_mobile.py:47-50`).

### 3.2 Desktop dictation — a cold process per press

- `OrbApi.transcribe_audio` re-launches `dictate.py` on every press
  (`assistant.py:690-694`); the process records 5 s (`dictate.py:15`) and imports
  `mlx_whisper` cold each time (`dictate.py:24`). Cold load is on the critical
  path *after* the recording, exactly as the comment at `dictate.py:8-9`
  concedes.

### 3.3 TTS truncation — only the first chunk is played (a bug)

- `B._speak_kokoro` collects **all** chunks and plays **`chunks[0]`** only
  (`assistant.py:592`, `:596`). Kokoro's English pipeline splits at `\n+`
  (`KokoroPipeline.__call__`, default `split_pattern=r"\n+"`) and then splits each
  segment at **510 phonemes** in `KokoroPipeline.en_tokenize`. `B._to_speech`
  collapses all whitespace (`assistant.py:227`), so the newline split is inert —
  but the 510-phoneme split still yields more than one chunk for a long reply.
  **Consequence:** a reply longer than roughly 510 phonemes (~90 words) is spoken
  only up to the first chunk; the rest is silently dropped.

### 3.4 Orchestration — speech waits for the whole reply, and the orb stays busy

- `B.ask` calls `s.c.chat(...)` and only starts speech after it returns
  (`assistant.py:513`, `:539`). Streaming `text` deltas arrive at `B.ev` while the
  model writes (`:397`) but are thrown away, so TTS cannot begin until the reply
  is complete.
- Busy is set at the top of the turn (`assistant.py:423`) and cleared only inside
  `B.si`, after the join **and** a padding sleep (`:654`, `:655`). So during
  playback the orb is still "working" and a new turn is refused with "Freeda is
  still working." (`:422`). The padding sleep is sized from
  `len(speech)*0.055` (`:654`) — which, given the truncation in §3.3, is longer
  than the audio actually played for long replies.
- Scope note: this busy-while-speaking defect is the **desktop** path. The phone
  clears busy right after the model returns (`assistant.py:541`) and does not run
  `B.si`; the phone plays no TTS in this code (no speech/player path in
  `index.tsx`).

## 4. The two briefs, reconciled

Brief B (the second agent) checked only `assistant.py`; it did not have the phone,
bridge or transcription files. Every finding it stated is correct, and I confirmed
each against this tree:

| Brief B's finding | Verdict | Evidence |
| --- | --- | --- |
| Long replies cut off (`chunks[0]`) | Confirmed | §3.3 |
| Speech waits for the whole LLM reply | Confirmed | `assistant.py:513`, `:539` |
| The orb stays busy while talking | Confirmed | `assistant.py:423`, `:654-655` |
| Desktop dictation starts cold | Confirmed | `assistant.py:690-694`, `dictate.py:24` |
| Phone silence detection must run on the phone | Confirmed | `index.tsx:2190-2193`, `:2138-2142` |
| A queue instead of `ASR_LOCK` will not help one worker | Confirmed | `mobile_bridge.py:1963`, `:2020-2027` |

Two refinements Brief B could not make:

1. **The busy-while-speaking defect is desktop-only** (§3.4); the fix must target
   the `source != "mobile"` branch.
2. **Sentence-streaming is already possible locally**, because the incremental
   `text` deltas already reach `B.ev` (§2, `assistant.py:397`). Phase VL4 is a
   change in this repo, not a dependency on a backend.

One caution on Brief B's step 2: Kokoro is **already** a process-level singleton
(`B._kokoro` / `B._kokoro_lock`, `assistant.py:568-582`) and the weights are
present at `~/models/kokoro-82m`. The only defect is that it loads **lazily** on
the first utterance, so "warm it at startup" is the fix — the caching does not
need to change.

## 5. Phases

Each phase sits behind its own flag (default off) unless §9 says otherwise, and
must prove the flag-off path unchanged with a regression test (invariant §7).

### VL0 — Measure the stages  [flag: `FREEDA_VOICE_TIMING`, default off]

**Depends on:** nothing. **Do this first.**

Stamp four boundaries — end of speech, transcript ready, first model `text`, first
audio — on both the phone and desktop paths, and log the deltas. This is Brief B's
step 1 and the only way to know whether STT or the model is the bottleneck.

- Add a small timing helper and log lines at: `finishRecording` (phone, end of
  speech), `transcribe_mobile_audio` return / `OrbApi.transcribe_audio` return
  (transcript), `B.ev` on the first `text` (first model text), and `B.sk` first
  chunk (first audio).
- No behaviour change; timing values only, no content, no secrets.
- **Acceptance:** one phone utterance and one desktop utterance each print the
  four deltas; the numbers are recorded in the plan's status entry.

### VL1 — One warm speech worker  [flag: `FREEDA_SPEECH_WORKER`, default off]

**Depends on:** VL0 (to prove the gain).

Keep Whisper loaded once and warm, and Kokoro warm in the desktop process, so no
utterance pays a cold load.

- A persistent worker interpreter imports `faster-whisper` (or `mlx_whisper`) and
  Kokoro **once**, does a dummy warm run, and serves requests; the phone bridge and
  the desktop dictation path both use it. `mobile_bridge.transcribe_mobile_audio`
  stops spawning a process per utterance (`:2022`); `OrbApi.transcribe_audio` stops
  spawning `dictate.py` (`:690-694`).
- Warm Kokoro in the desktop process at startup instead of on first speech
  (`B._kokoro_model`).
- Keep the single-worker serialisation honest: one worker still serves one
  utterance at a time; that is fine for a single owner (Brief B's own caveat).
- **Acceptance:** the VL0 deltas drop for the second and later utterances; a
  test drives the worker with a fake module and asserts no per-call model
  construction.

### VL2 — End-of-speech detection  [flag: `FREEDA_VOICE_VAD`, default off]

**Depends on:** VL1 (the server side must be able to accept a trimmed clip).

Replace the phone's fixed 5 s cap with silence detection so the recording stops
near when the owner stops talking.

- v1: enable `RecordingOptions.isMeteringEnabled`, watch `RecordingStatus.metering`
  in a `statusListener`, and call `finishRecording` after about 0.8 s below a
  threshold, with a 60 s safety maximum (owner decision DV3; tune in a noisy room).
- Keep the manual stop (tapping the mic) exactly as it is (`toggleMic`,
  `index.tsx:2204-2211`).
- Server side: `transcribe_mobile.py` already passes `vad_filter=True`
  (`transcribe_mobile.py:23`); keep it, and let the clip be short.
- **Acceptance:** a short utterance ends well before 5 s; a silent tap still
  returns "No speech detected." (`index.tsx:2160`).

### VL3 — Streamed TTS playback  [flag: `FREEDA_TTS_STREAM`, default off]

**Depends on:** nothing (can run in parallel with VL1/VL2).

Play every chunk as it is produced, through one persistent player, and clear busy
when playback actually ends.

- VL3.0 (the bug): play **all** chunks, not `chunks[0]` (`assistant.py:596`). See
  DV1 for whether this one-line fix ships unflagged as a bug fix or under the flag.
- VL3.1: play each chunk as generated instead of collecting then writing one WAV
  and calling `afplay` (`assistant.py:592-601`); reuse one audio output stream.
- VL3.2: clear busy when playback actually ends, not on the `len(speech)*0.055`
  padding estimate (`assistant.py:654`), so the orb leaves "speaking" when the
  speech does.
- **Acceptance:** a long reply is spoken in full; the orb returns to idle within
  ~0.2 s of the audio ending; a test with a fake model yielding two chunks asserts
  both are played.

### VL4 — Speak while thinking  [flag: `FREEDA_TTS_EARLY`, default off]

**Depends on:** VL3 (the streamed player).

Feed complete sentences to the TTS queue as the model writes, instead of waiting
for the full reply.

- `B.ev` already receives incremental `text` deltas (`assistant.py:397`); accumulate
  them, split at sentence boundaries (the same logic `A.rz` uses, `:251`), and push
  finished sentences to the TTS queue. Skip code blocks.
- Keep the stable prompt prefix untouched (invariant §7); this is input/timing only.
- **Acceptance:** first audio starts before the reply is complete; the spoken text
  equals `_to_speech(reply)`; code blocks are not spoken.

### VL5 — Interruption (and optional streaming mic)

**Depends on:** VL3.

- VL5a — interruption [flag: `FREEDA_VOICE_INTERRUPT`, default off]: opening the mic
  stops playback, clears the TTS queue, and (DV4) either cancels the in-flight turn
  or only stops the audio.
- VL5b — streaming mic (optional, largest; DV5): `useAudioStream` with
  `AudioStreamOptions.onBuffer` gives real-time PCM (`expo-audio@58.0.12`; §2), so
  partials could be transcribed from a growing buffer. Whisper is not natively
  streaming, so this is the most work and is deferred unless VL0–VL4 leave a real
  gap.

## 6. Flags

All default **off**; today's behaviour must be byte-for-byte unchanged with every
flag off (invariant §7).

| Flag | Phase | What it turns on |
| --- | --- | --- |
| `FREEDA_VOICE_TIMING` | VL0 | four-stage timing logs |
| `FREEDA_SPEECH_WORKER` | VL1 | persistent, warm speech worker (Whisper + Kokoro) |
| `FREEDA_VOICE_VAD` | VL2 | phone silence detection replacing the 5 s cap |
| `FREEDA_TTS_STREAM` | VL3 | streamed, complete Kokoro playback + accurate busy |
| `FREEDA_TTS_EARLY` | VL4 | sentence-by-sentence TTS during the turn |
| `FREEDA_VOICE_INTERRUPT` | VL5a | barge-in: mic stops playback / cancels the turn |

Existing flags touched: none. `FREEDA_TTS`, `FREEDA_TTS_ENGINE`, `FREEDA_KOKORO_*`,
`FREEDA_ASR_MODEL`, `FREEDA_ASR_PYTHON` keep their meanings.

## 7. Tests and acceptance

- **Unit (Python):** `_speak_kokoro` plays all chunks (fake model, two chunks);
  `B.ev` accumulates `text` deltas and emits sentence events (VL4); the warm worker
  is reused and no model is constructed per call (VL1); flag-off regression for
  each phase.
- **Mobile:** the silence-detection logic has a unit test in the app's test setup
  if one exists (UNKNOWN — check `freeda-mobile` before adding); otherwise it is an
  on-device manual step (ML), one deliberate pass, no loop (root `AGENTS.md` §8).
- **Measured acceptance:** VL0 records p50/p95 per stage before the change and
  after each phase; the plan's status entry holds the numbers with a date and
  commit. No invented targets — the goal is a visible drop, not a number in a doc.
- **Regression:** the whole existing suite must stay green against the owner's own
  baseline; the flag-off path is the default path and is covered per phase.

## 8. Risks and invariants

- **Restarts are the owner's job** (root `AGENTS.md` §2). The bridge and the
  desktop workspace both load these modules; this plan never restarts them, and
  reports which process needs a restart and why.
- **Single worker.** One warm worker still serialises utterances; a second
  concurrent speaker waits. Acceptable for one owner; note it, do not build a pool
  without a measured need.
- **Local device audio.** Streamed playback and barge-in are live-UI-adjacent; test
  with a fake model/player, and do at most one deliberate on-device pass per
  verification.
- **No content in logs.** Timing logs carry durations, never transcripts or
  prompts (root `AGENTS.md` §6).
- **Politeness to the desktop.** Warming Kokoro and holding an audio stream must
  not keep the awake-blocker or a Core Audio device busy when idle; release the
  stream when not speaking (see `docs/decisions/0104-keep-the-mac-awake.md`).

## 9. Owner decisions

- **DV1 — the truncation fix.** Ship the `chunks[0]` fix (VL3.0) unflagged as a bug
  fix (it restores the intended behaviour: speak the whole reply), or keep it under
  `FREEDA_TTS_STREAM`? *Recommended: unflagged bug fix, its own commit.*
- **DV2 — the phone model.** Keep `faster-whisper` `small` on CPU (current,
  `transcribe_mobile.py:18`), switch the phone to `mlx_whisper large-v3-turbo` like
  the desktop (`dictate.py:26-28`) for consistency and speed, or make it an env
  choice? *Recommended: measure in VL0, then prefer the mlx model if it wins.*
- **DV3 — silence thresholds.** Start at ~0.8 s below threshold and a 60 s safety
  max; confirm the level in a noisy room.
- **DV4 — interruption semantics.** Does opening the mic stop only playback, or
  also cancel the in-flight turn? *Recommended: stop playback immediately; cancel
  the turn only if the owner then speaks.*
- **DV5 — streaming mic.** Do VL5b (real-time PCM partials) at all, or stop after
  VL5a? *Recommended: defer VL5b until VL0–VL4 are measured.*
- **DV6 — where the worker lives.** The phone bridge (`mobile_bridge.py`) and the
  desktop workspace are separate processes. One shared worker daemon both talk to,
  or one warm worker inside each process? *Recommended: one warm worker per process
  first (simpler); a shared daemon only if two cold starts still hurt.*

## 10. Deviations and UNKNOWN

- **UNKNOWN — `freeda-mobile` test setup.** Whether the Expo app has a unit-test
  harness for the recorder logic. Check `freeda-mobile/` before writing VL2's test;
  if none, VL2 is manual on-device.
- **UNKNOWN — Skydive's code.** Brief B noted it has not seen the Open Skydive loop
  it compares against; the "as seamless as Skydive" target is a felt goal, not a
  measured budget here.
- **UNKNOWN — real-world thresholds.** The 0.8 s / 60 s values are starting points
  from Brief B, not measurements on this owner's microphone.
- **Deviation — none yet.** No code has changed; this is a plan only.
