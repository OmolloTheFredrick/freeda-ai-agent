# 0214: Voice-pipeline latency — grounded reconciliation and new track

- Date: 2026-12-16
- Status: confirmed
- Source: a second agent brief (an ordered seven-step latency plan for TTS/STT)
  the owner asked to check against the code, plus the owner's original latency
  question ("slow first use, a listening-duration limit, slow transcription — as
  seamless as Skydive").

## Question

Are the second brief's findings correct against this repository, and how should
the voice-latency work be planned?

## Finding

Checked at `844302f` on `feat/ihsan-demo`. Every finding the second brief stated
is confirmed:

- **Long replies are truncated.** `B._speak_kokoro` collects all chunks and plays
  only `chunks[0]` (`assistant.py:592`, `:596`). `KokoroPipeline.en_tokenize`
  splits any segment at 510 phonemes, and `B._to_speech` collapses newlines
  (`assistant.py:227`), so a reply longer than ~90 words yields more than one
  chunk and only the first is spoken.
- **TTS waits for the whole reply.** `B.ask` starts speech only after
  `s.c.chat(...)` returns (`assistant.py:513`, `:539`).
- **The orb stays busy while talking.** Busy is set at `assistant.py:423` and
  cleared only in `B.si` after playback and the padding sleep (`:654-655`). This
  is the **desktop** path only: the phone clears busy at `:541` and plays no TTS.
- **Desktop dictation starts cold.** `OrbApi.transcribe_audio` re-launches
  `dictate.py` per press (`assistant.py:690-694`), and that process imports
  `mlx_whisper` cold (`dictate.py:24`).
- **The phone's 5 s cap is a fixed timer.** `index.tsx:2190-2193` force-finishes
  recording; the file is base64'd only after it stops (`:2138`, `:2142`), so
  silence detection must run on the phone. `expo-audio@58.0.12` supports it
  (`RecordingOptions.isMeteringEnabled`, `RecordingStatus.metering`).
- **A queue will not fix `ASR_LOCK`.** `transcribe_mobile_audio` runs one worker
  process per utterance under one lock (`mobile_bridge.py:1963`, `:2020-2027`),
  and `transcribe_mobile.py:19` reloads the model each call.

Two refinements the brief could not make (it saw only `assistant.py`): the
busy-while-speaking defect is desktop-only, and sentence-streaming is already
possible because incremental `text` deltas reach `B.ev` (`assistant.py:397`;
`opencode.py:353`, `local_qwen_client.py:2430`). One correction to its plan:
Kokoro is **already** a process-level singleton (`assistant.py:568-582`) — only
its lazy first load is a defect.

## Consequence

- New track **`docs/VOICE_LATENCY_PLAN.md`** (r1, phases `VL0`–`VL5`): VL0
  timing, VL1 one warm speech worker, VL2 end-of-speech detection, VL3 streamed
  playback (incl. the truncation bug), VL4 speak-while-thinking, VL5 interruption.
  Flags `FREEDA_VOICE_TIMING`, `FREEDA_SPEECH_WORKER`, `FREEDA_VOICE_VAD`,
  `FREEDA_TTS_STREAM`, `FREEDA_TTS_EARLY`, `FREEDA_VOICE_INTERRUPT` — all default
  off. Owner decisions `DV1`–`DV6` recorded in the plan (§9).
- **No code changed.** Highest decision was 0213.
