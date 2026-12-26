"""Standalone dictation worker: records 5s, transcribes with MLX, prints the text."""
import os
import sys
import tempfile


def main() -> int:
    # Keep the recorder imports fast: mlx_whisper is imported only after the
    # recording has finished, so a cold model import cannot eat into the 5s.
    import sounddevice as sd
    import soundfile as sf

    sr = 16000
    print("[dictate] Listening...", file=sys.stderr, flush=True)
    audio = sd.rec(int(5.0 * sr), samplerate=sr, channels=1, dtype="float32")
    sd.wait()

    fd, path = tempfile.mkstemp(suffix=".wav")
    os.close(fd)
    sf.write(path, audio, sr)

    print("[dictate] Transcribing...", file=sys.stderr, flush=True)
    try:
        import mlx_whisper

        result = mlx_whisper.transcribe(
            path,
            path_or_hf_repo="mlx-community/whisper-large-v3-turbo",
            verbose=False,
        )
        print((result.get("text") or "").strip())
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
