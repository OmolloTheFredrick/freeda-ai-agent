"""Transcribe one audio file for the mobile microphone.

Run in a separate interpreter so the WebSocket bridge does not need the ASR
stack imported into its own environment. Prints the transcript to stdout; any
diagnostics go to stderr.

Usage: python transcribe_mobile.py /path/to/recording.m4a
"""
from __future__ import annotations

import os
import sys


def transcribe_with_faster_whisper(path: str) -> str:
    from faster_whisper import WhisperModel

    model_name = os.environ.get("FREEDA_ASR_MODEL", "small")
    model = WhisperModel(model_name, device="cpu", compute_type="int8")
    segments, _info = model.transcribe(
        path,
        beam_size=1,
        vad_filter=True,
        condition_on_previous_text=False,
    )
    return " ".join(segment.text.strip() for segment in segments).strip()


def transcribe_with_mlx(path: str) -> str:
    import mlx_whisper

    result = mlx_whisper.transcribe(
        path,
        path_or_hf_repo="mlx-community/whisper-large-v3-turbo",
        verbose=False,
    )
    return (result.get("text") or "").strip()


def main() -> int:
    if len(sys.argv) != 2:
        print("usage: transcribe_mobile.py <audio-file>", file=sys.stderr)
        return 2

    path = sys.argv[1]
    try:
        text = transcribe_with_faster_whisper(path)
    except ImportError:
        try:
            text = transcribe_with_mlx(path)
        except ImportError:
            print(
                "No ASR backend installed (need faster-whisper or mlx-whisper)",
                file=sys.stderr,
            )
            return 1
    except Exception as exc:
        print(f"Transcription error: {exc}", file=sys.stderr)
        return 1

    print(text)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
