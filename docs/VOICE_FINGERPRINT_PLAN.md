# Voice fingerprinting — recognising whose voice (plan)

Proposed track: **VF** (VF0–VF4).

Status: **proposed**. Nothing in this plan is built, scheduled or flagged. There
is no enrolment store, no speaker-embedding model, no `FREEDA_VOICE_FINGERPRINT`
flag and no change to the ASR path in the repository today. This document records
the owner's question and the explored design so the work can be ordered later; it
is not a commitment and it does not authorise any change.

Written 2026-11-28 from one owner question: *"Is there a way to voice fingerprint
audio so you know when it's me talking vs background noise?"*

Basis: the code, read on 2026-11-28 (symbols named; line numbers are hints).

Companion documents: `docs/HOSTED_FREEDA_PLAN.md` (the same proposed-track shape);
`docs/FREEDA_MASTER_DEVELOPMENT_PLAN.md` W14 (identity for non-owners) and
`docs/Freeda Principals, Memory, Sessions and Agent Policy (Implementation Spec
v3).md` (principals, isolation, taint).

Authority: the code wins on facts. Line numbers drift; re-verify before quoting
one. Where this plan and `AGENTS.md` disagree on a working rule, `AGENTS.md`
wins. The prefix is `VF` rather than `V` because `V1`–`Vn` already mean
verification items in `docs/IMPLEMENTATION_PLAN.md`.

## 1. The two questions this answers

"Me vs background noise" is really two separate problems, and they need two
different tools:

| Question | Tool | What it is good at |
| --- | --- | --- |
| Is there speech here at all? | **VAD** (voice-activity detection) | Rejects silence, fans, music, clatter — anything that is not a human voice |
| Whose voice is this? | **Speaker embeddings** (+ a threshold) | Tells the owner's voice from another person, a TV, or a shared room |

Today the repo answers only the first, weakly: Whisper runs with
`vad_filter=True` (`transcribe_mobile.py:20`, `transcribe_with_faster_whisper`).
That stops Whisper inventing words over dead air; it says nothing about *who* is
speaking. A fingerprint needs the second row.

## 2. What already exists (grounded)

- **Audio already reaches one function.** Every phone recording is base64-decoded
  and transcribed in `mobile_bridge.transcribe_mobile_audio`
  (`mobile_bridge.py:1270`), which writes a temp file and shells out to the ASR
  worker `ASR_WORKER = transcribe_mobile.py` (`mobile_bridge.py:1231`) under
  `_find_asr_python()` (`mobile_bridge.py:1236`). A payload over 15 MB is refused.
  This is the single chokepoint a fingerprint would sit in.
- **ASR is Whisper, with a VAD.** `transcribe_mobile.py:15`
  (`transcribe_with_faster_whisper`, `vad_filter=True`) with a
  `mlx-whisper` fallback (`transcribe_mobile.py:29`). Mac dictation uses the same
  `mlx_whisper` stack (`dictate.py:24`).
- **The audio libraries are already in the tree.** `requirements.txt:417`
  (`torch==2.14.1`), `:121` (`librosa==0.11.0`), `:400` (`soundfile==0.14.0`),
  `:161` (`numpy==2.3.5`). No `speechbrain`, `resemblyzer` or `pyannote` dep
  exists yet.
- **Identity is resolved from the transport, not the waveform.**
  `freeda_core/access.py:316` (`resolve_principal`) maps a surface (phone, TV,
  Telegram) to a principal; the phone token still collapses to the owner —
  *"Shared token maps to the owner until Phase 9 device pairing exists"*
  (`freeda_core/access.py:337`). `mobile_bridge.py:473` (`_principal_note`) and
  `:503` (`_identity_reply`) describe that principal to the model in text.
  `PHONE_MODES` (`mobile_bridge.py:260`) includes a `"voice"` mode, but it is an
  input *mode*, not a voice check.
- **Identity on disk is markdown, with no biometric field.**
  `pyclaw/pyclaw/agent/identity.py:13`–`:25` are `SOUL.md`, `USER.md`,
  `MEMORY.md`, `IDENTITY.md` under `~/.pyclaw`, created by
  `ensure_identity_files` (`identity.py:39`). Its template lists "Preferred
  voices for TTS" and "Speaker/room names" (`identity.py:502`) — output-voice and
  room metadata, not a voiceprint.
- **What Freeda *says* with.** `audio_client.py:19` (`DEFAULT_VOICE_ID`) and
  `:22` (`speak`) drive Fish Audio TTS. That is the voice Freeda speaks in
  (output), the mirror image of the input problem here.

Watch the name: `FREEDA_VOICE_INDEX` (`assistant.py:578`) is an unrelated TTS
voice index. The input flag in this plan is deliberately `FREEDA_VOICE_FINGERPRINT`.

## 3. What is missing (the actual gap)

- **No speaker model and no embedding.** Nothing in the tree turns a waveform
  into a speaker vector.
- **No enrolment.** There is nowhere to store "this is the owner's voice", and no
  flow to record it. `write_private` (`freeda_core/paths.py:37`, atomic + 0600)
  and `ensure_private_dir` (`:29`, 0700) exist but hold no biometrics.
- **No gate on the turn.** `transcribe_mobile_audio` transcribes whatever it is
  given; a second speaker or a TV in the room is accepted as the owner's words.
- **No threshold, no decision surface.** There is nothing that says "accept",
  "another speaker" or "noise" and nothing that would log which.

## 4. Design (proposed)

**Pipeline:** VAD gate → speaker embedding per utterance → cosine similarity
against the enrolled owner vector → threshold decision.

- **VAD.** Reuse what is present (Whisper's `vad_filter`) or add `silero-vad`,
  which is small and CPU-fast, in front of the embedding step.
- **Embedding.** One model that maps a few seconds of speech to a fixed vector.
  Preferred default: **SpeechBrain ECAPA-TDNN** (`spkrec-ecapa-voxceleb`,
  ~192-dim); `torch` is already a dependency. Alternatives, rejected or held:
  `pyannote.audio` (also gives diarization — overkill for one owner unless a
  shared room appears), `resemblyzer` (lighter, less accurate), WeSpeaker /
  3D-Speaker.
- **Enrolment.** Record 3–5 short clips of the owner; store the **mean**
  embedding, not the audio — see §6.
- **Decision.** Cosine similarity against the enrolled vector, with a tuned
  threshold (~0.7 is a starting value, not a fact). Below threshold ⇒ treat as
  another speaker or noise, and record that as data, not as an error.

**What each outcome does:**

| Outcome | Meaning | Proposed action |
| --- | --- | --- |
| Owner | similarity ≥ threshold | Transcribe as today; the turn runs as the owner |
| Another speaker | similarity < threshold but speech | Do not attribute to the owner; tag the transcript as unverified, or drop it (owner choice, §9) |
| No speech | VAD finds none | Skip Whisper entirely; cheaper and quieter |

## 5. Where it hooks, and the flag

One new step inside `mobile_bridge.transcribe_mobile_audio`
(`mobile_bridge.py:1270`), beside the existing worker call, so every surface that
already funnels audio gets the check for free. The embedding model runs in the
same isolated interpreter the ASR worker already uses (`_find_asr_python`,
`mobile_bridge.py:1236`), not in the bridge process.

- Flag: `FREEDA_VOICE_FINGERPRINT` (default **off**).
- Flag off ⇒ `transcribe_mobile_audio` behaves exactly as today (regression
  test required, `AGENTS.md` §7).
- Flag on but no enrolment ⇒ fall back to today's behaviour and say so once; do
  not block the turn.
- Never block the turn: same soft-budget discipline as pre-turn retrieval.

## 6. Biometric privacy and taint

A voiceprint is **biometric data**. This plan holds it to the root `AGENTS.md`
§6 rules and to the Spec v3 invariants:

- **Store the embedding, not the voice.** The enrolment audio is discarded after
  the vector is computed; only the vector is kept, encrypted, under the owner's
  private root (`freeda_core/paths.py:24` `principal_root`, `:37`
  `write_private`).
- **Never in memory, journals, notices, `meta` or audit rows.** Log the decision
  and the score, never the vector or the audio.
- **Owner-only.** Fingerprinting identifies the *owner*; it must never be used to
  hand owner memory to anyone else, and it must not become a way around the
  principal system (`freeda_core/access.py:316`).
- **Consent.** Enrolment is an owner action, with the owner's explicit consent,
  never a background job.
- **Taint.** A clip that fails the check is untrusted; any content derived from it
  can only propose, never commit (`AGENTS.md` §7 taint rule).
- **No self-escalation.** Enrolling, re-enrolling or clearing a voiceprint is an
  owner CLI action or an approval-card action, never a chat instruction.

## 7. Phases

Each phase ships behind the flag, default off, with today's behaviour unchanged
and a flag-off regression test (`AGENTS.md` §7). No phase flips a default.

### VF0 — enrolment store and CLI [proposed]

Add a private, per-principal voiceprint store (embedding + threshold + model id)
using `write_private` / `ensure_private_dir`. Owner CLI to enrol, list and clear
(`freeda voice enrol|list|clear`), never from chat. No model yet.

### VF1 — embedding + decision in the ASR worker [proposed]

Add the VAD → embedding → threshold step in the worker interpreter and call it
from `transcribe_mobile_audio`. Ship `FREEDA_VOICE_FINGERPRINT` (default off),
with a fake-embedding test so the suite never loads a real model.

### VF2 — surface the decision [proposed]

Honour the §4 table: transcribe / tag-unverified / skip. Expose "who" on the
turn's `meta` as a coarse label (`owner` / `other` / `noise`), never the score or
vector. Decide where an "other" transcript goes (§9).

### VF3 — backend coverage [proposed]

Extend past the phone: `dictate.py` and any other capture path. Diarization
(`pyannote`) only if a shared-room case appears.

### VF4 — hardening [proposed]

Threshold tuning guidance, a drift check when the model id changes, and a
re-enrolment prompt when similarity drops steadily. Still owner-only.

## 8. Tests and acceptance

- Flag off: `transcribe_mobile_audio` output and behaviour are byte-identical to
  today (regression test).
- With a scripted fake embedding, similarity ≥ threshold ⇒ owner path; below ⇒
  "other"; VAD-silent ⇒ skipped, and Whisper is not called.
- No audio or vector ever appears in logs, journals, notices, `meta` or audit.
- Clear/re-enrol takes effect on the next clip, not the next restart.
- Chat can never enrol, re-enrol or clear a voiceprint.
- A clip that fails the check cannot commit to memory or self (taint).
- Real models are not loaded in tests; at most one trivial live clip on a free
  path, in a scratch directory, per `AGENTS.md` §8.

## 9. Open questions for the owner

1. **Unverified clips.** When it is not the owner, transcribe-and-tag, or drop
   the audio? (Tagging is honest; dropping is safer.)
2. **Threshold.** Accept a tuned default (~0.7) or make it an owner setting?
3. **Second speakers.** Is anyone else ever allowed to talk to the phone — if so,
   is that a principal (Spec v3) or just "not the owner"?
4. **Diarization.** Is a shared-room / multi-speaker case real enough to want
   `pyannote` now, or is single-owner verification enough to start?
5. **Model choice.** ECAPA-TDNN as the default, or evaluate `resemblyzer` for a
   smaller footprint first?

## 10. Out of scope

- **Not** using a voiceprint to authenticate access, unlock accounts or skip an
  approval. It is a best-effort signal, not a security control.
- **Not** storing raw voice, and **not** sending audio to any third party.
- **Not** replacing the principal system: identity still comes from the surface
  (`freeda_core/access.py:316`); fingerprinting only tells the owner's voice from
  others on a capture it already receives.
- macOS/MLX-only shortcuts are out; the embedding step is CPU-portable, since the
  hosted core (`docs/HOSTED_FREEDA_PLAN.md`) may run off the Mac.

## 11. Relationship to existing plans

- **Overlaps W14 / Spec phase 9** (identity for non-owners): VF is an *input
  signal*, not a new principal mechanism. Reconcile before building either.
- **Sits beside `transcribe_mobile.py`** — it shares the worker interpreter and
  the same 15 MB payload cap.
- **Shares the flag-and-regression discipline** of every other track, and the
  biometric storage rule above is the stricter reading of `AGENTS.md` §6.

## 12. Suggested first slice

**VF0 + VF1, owner-only, phone path only, behind
`FREEDA_VOICE_FINGERPRINT` (default off).** Enrol the owner, verify one recorded
clip scores as the owner and one other clip does not, and prove the flag-off path
is unchanged. VF2 (what happens to a non-owner clip) waits for the owner's answer
to §9.1.
