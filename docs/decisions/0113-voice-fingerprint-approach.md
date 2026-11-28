# 0113: Voice fingerprinting uses VAD plus a speaker embedding, behind a flag

- Date: 2026-11-28
- Status: accepted (a design choice for a proposed plan; nothing is built)
- Source: owner question — *"Is there a way to voice fingerprint audio so you know
  when it's me talking vs background noise?"* — recorded as
  `docs/VOICE_FINGERPRINT_PLAN.md`

## Question

Can Freeda tell the owner's voice from background noise and other speakers, and if
so, which mechanism and at which seam in the code?

## Finding

- **The ASR path gates non-speech, not speaker.** `transcribe_mobile.py:20`
  (`transcribe_with_faster_whisper`) runs Whisper with `vad_filter=True`, which
  suppresses silence/noise so Whisper does not invent words; it carries no
  identity information. There is no speaker-embedding code or model anywhere in
  the tree (grep for `speechbrain`/`resemblyzer`/`pyannote`: none).
- **Every phone recording passes one function.** `mobile_bridge.py:1270`
  (`transcribe_mobile_audio`) writes a temp file and shells out to the ASR worker
  `ASR_WORKER = transcribe_mobile.py` (`mobile_bridge.py:1231`) under
  `_find_asr_python()` (`mobile_bridge.py:1236`). A payload over 15 MB is refused.
- **The audio stack is already present.** `requirements.txt:417` (`torch==2.14.1`),
  `:121` (`librosa==0.11.0`), `:400` (`soundfile==0.14.0`), `:161`
  (`numpy==2.3.5`); no speaker-model dependency is installed.
- **Identity is transport-resolved, not waveform-resolved.**
  `freeda_core/access.py:316` (`resolve_principal`) maps a surface to a principal,
  and the phone token still collapses to the owner — *"Shared token maps to the
  owner until Phase 9 device pairing exists"* (`freeda_core/access.py:337`).

## Consequence

- **Two tools, not one.** VAD answers "speech vs noise"; a speaker embedding
  answers "whose speech". Whisper's `vad_filter` is the first, already present;
  the second is the new work.
- **Default embedding model:** SpeechBrain ECAPA-TDNN
  (`spkrec-ecapa-voxceleb`), because `torch` is already a dependency;
  `resemblyzer` (smaller, less accurate) and `pyannote` (adds diarization) are the
  named alternatives.
- **One hook, one flag.** The check sits beside the worker call in
  `transcribe_mobile_audio`, runs in the worker interpreter, and ships behind
  `FREEDA_VOICE_FINGERPRINT` (default off). `FREEDA_VOICE_INDEX`
  (`assistant.py:578`) is an unrelated TTS index and must not be reused.
- **Store the embedding, not the audio.** The vector only, encrypted and
  owner-private via `write_private` (`freeda_core/paths.py:37`); never in memory,
  journals, notices, `meta` or audit rows. A voiceprint is biometric data.
- **Not a security control.** It is a best-effort input signal; it never
  authenticates access or skips an approval, and it never widens a principal's
  reach.
- Plan and phases: `docs/VOICE_FINGERPRINT_PLAN.md` (proposed track VF). This
  record adds no code, flag or config.
