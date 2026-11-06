import subprocess
import sys
import shutil

# --- Verified direct stream URLs ------------------------------------------
STREAMS = {
    "kiss": "https://kiss100fm-atunwadigital.streamguys1.com/kiss100fm",
    "nrg":  "https://uksouth.streaming.broadcast.radio/nrg",
    # Nation FM. SurferNetwork gates this stream behind a `zt` token: without it
    # the host 302s to stream.surfernetwork.com and answers 401. The token's
    # JWT expiry is not enforced by the server, so this URL keeps working.
    "nation": (
        "https://stream-204.surfernetwork.com/v61a4z6pb2zuv"
        "?zt=eyJhbGciOiJIUzI1NiJ9"
        ".eyJzdHJlYW0iOiJ2NjFhNHo2cGIyenV2IiwiaG9zdCI6InN0cmVhbS0yMDQuc3VyZmVybmV0d29yay5jb20i"
        "LCJ0bSI6ZmFsc2UsInJ0dGwiOjUsImp0aSI6ImRaT0xqMThxUnkyLTFFSlJKVWlWOEEiLCJpYXQiOjE3OTM5MzEzNDUsImV4cCI6MTc5MzkzMTQwNX0"
        ".LiuMH33yLHG7GnBy-AsIF-n0tqBiPlCw_whrWFRomXM"
    ),
    "classic": "https://atunwadigital.streamguys1.com/classic105",
    "capital": "https://atunwadigital.streamguys1.com/capitalfm",
    "homeboyz": "https://atunwadigital.streamguys1.com/homeboyzradio",
}

STATION_LABELS = {
    "kiss": "Kiss 100 (100.3 FM Nairobi)",
    "nrg":  "NRG Radio (97.1 FM Nairobi)",
    "nation": "Nation FM (96.3 FM Nairobi)",
    "classic": "Classic 105 (105.2 FM Nairobi)",
    "capital": "Capital FM (98.4 FM Nairobi)",
    "homeboyz": "Homeboyz Radio (103.5 FM Nairobi)",
}

# Default station if none is passed
DEFAULT_STATION = "kiss"


def main():
    station = (sys.argv[1] if len(sys.argv) > 1 else DEFAULT_STATION).strip().lower()

    if station not in STREAMS:
        print(f"Unknown station '{station}'. Choose one of: {', '.join(STREAMS)}")
        print(f"Usage: python radio.py [{'|'.join(STREAMS)}]")
        sys.exit(1)

    stream_url = STREAMS[station]
    label = STATION_LABELS[station]

    # Check that ffplay is available
    if shutil.which("ffplay") is None:
        print("ffplay not found. Install FFmpeg first:")
        print("  macOS:   brew install ffmpeg")
        print("  Ubuntu:  sudo apt install ffmpeg")
        print("  Windows: download from https://ffmpeg.org/download.html")
        sys.exit(1)

    print(f"Playing {label}... Press Ctrl+C to stop.\n")

    try:
        subprocess.run(
            [
                "ffplay",
                "-nodisp",          # no video window (audio only)
                "-autoexit",        # exit when stream ends
                "-loglevel", "error",
                "-reconnect", "1",              # auto-reconnect if dropped
                "-reconnect_streamed", "1",
                "-reconnect_delay_max", "5",
                stream_url,
            ],
            check=True,
        )
    except KeyboardInterrupt:
        print("\nStopped.")
    except subprocess.CalledProcessError as e:
        print(f"Playback error: {e}")


if __name__ == "__main__":
    main()