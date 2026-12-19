import os
import subprocess
from typing import Iterable, Union

from dotenv import load_dotenv
from fishaudio import FishAudio
from fishaudio.types import TextEvent, FlushEvent

# Load environment variables from .env file
load_dotenv()

# Initialize once at module level. Reads FISH_AUDIO_TOKEN from environment.
_api_key = os.getenv("FISH_AUDIO_TOKEN")
if not _api_key:
    raise ValueError("FISH_AUDIO_TOKEN is not set in the environment or .env file.")

_client = FishAudio(api_key=_api_key)

DEFAULT_VOICE_ID = "b347db033a6549378b48d00acb0d06cd"


def speak(
    text_or_stream: Union[str, Iterable],
    output_file: str = "output.mp3",
    reference_id: str = DEFAULT_VOICE_ID,
    audio_format: str = "mp3",
    use_websocket: bool = False,
    play_audio: bool = True,
) -> bytes:
    """
    Generate speech, save it to a file, and optionally play it.

    Args:
        text_or_stream:
            - str: Standard blocking HTTP synthesis (full text at once).
            - Iterable: Generator of strings / TextEvent / FlushEvent.
              Requires use_websocket=True.
        output_file: Path to save the resulting audio.
        reference_id: Fish Audio voice model ID.
        audio_format: Output format (mp3, wav, pcm, opus).
        use_websocket: Enable WebSocket streaming for incremental text.
        play_audio: If True, plays the generated audio through the system speakers.

    Returns:
        The complete audio as bytes.
    """
    if use_websocket:
        # WebSocket streaming path (for LLM tokens / generators)
        if isinstance(text_or_stream, str):
            raise ValueError(
                "use_websocket=True expects a generator/iterable, not a string."
            )

        # stream_websocket accepts strings, TextEvent, and FlushEvent
        audio_stream = _client.tts.stream_websocket(
            text_or_stream,
            reference_id=reference_id,
            format=audio_format,
            latency="balanced",  # ~300ms first-audio for interactive use
        )

        chunks = []
        for chunk in audio_stream:
            chunks.append(chunk)
        audio_bytes = b"".join(chunks)

    else:
        # Standard HTTP path (full text)
        if not isinstance(text_or_stream, str):
            raise TypeError("Set use_websocket=True when passing a generator.")

        # The SDK's stream() method uses HTTP streaming under the hood
        audio_bytes = _client.tts.stream(
            text=text_or_stream,
            reference_id=reference_id,
            format=audio_format,
        ).collect()

    # Persist to disk
    if output_file and audio_bytes:
        with open(output_file, "wb") as f:
            f.write(audio_bytes)

        # Play the audio on macOS (blocks until the speech finishes)
        if play_audio:
            try:
                subprocess.run(["afplay", output_file], check=True)
            except FileNotFoundError:
                print("[audio] afplay not found (are you on macOS?)")
            except subprocess.CalledProcessError as exc:
                print(f"[audio] Playback failed: {exc}")

    return audio_bytes

# -------------------------------------------------------------------
# Demo: LLM token streaming with FlushEvent at sentence boundaries
# -------------------------------------------------------------------
if __name__ == "__main__":
    # Simulates an LLM producing tokens one by one, with punctuation
    def fake_llm_tokens():
        tokens = [
            "Hello", " there", "!",          # sentence 1
            " How", " are", " you", "?",     # sentence 2
            " Bye", ".",                     # sentence 3
        ]
        for token in tokens:
            yield token

            # Flush immediately when we hit a sentence-ending punctuation.
            # This forces TTS to speak what's buffered without waiting
            # for the next sentence.
            if any(p in token for p in ".!?"):
                yield FlushEvent()

    # Run with WebSocket streaming + flush events
    speak(
        fake_llm_tokens(),
        output_file="llm_stream.mp3",
        use_websocket=True,
    )

    print("Saved llm_stream.mp3")

    # Also demonstrate standard non-streaming mode
    speak(
        "Hello from standard mode.",
        output_file="standard.mp3",
        use_websocket=False,
    )
    print("Saved standard.mp3")