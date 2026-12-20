import argparse
import re
import shutil
import subprocess
import sys
import time
from urllib.parse import parse_qs, urlencode, urlparse

# ==========================================
# CONFIGURATION
# ==========================================
TV_IP = "192.168.1.5"
TV_PORT = 5555
TV_ADDRESS = f"{TV_IP}:{TV_PORT}"

# Change this if your TV uses a different YouTube package.
YOUTUBE_PACKAGE = "com.google.android.youtube.tv"

ADB_TIMEOUT = 15
PLAYBACK_DELAY = 5


def run_adb_command(args, timeout=ADB_TIMEOUT, quiet=False):
    """Run ADB and return stdout. Return None if the command fails."""
    command = ["adb"] + args

    try:
        result = subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False
        )

        if result.returncode != 0:
            if not quiet:
                print(f"❌ Command failed: {' '.join(command)}")
                print(result.stderr.strip() or result.stdout.strip()
                      or "No error details returned.")
            return None

        return result.stdout.strip()

    except subprocess.TimeoutExpired:
        if not quiet:
            print(f"❌ ADB command timed out after {timeout}s.")
        return None

    except FileNotFoundError:
        print("❌ ADB is not installed or is missing from PATH.")
        sys.exit(1)

    except OSError as exc:
        if not quiet:
            print(f"❌ Could not execute ADB: {exc}")
        return None


def adb(args, timeout=ADB_TIMEOUT, quiet=False):
    """Run an ADB command against the configured TV."""
    return run_adb_command(
        ["-s", TV_ADDRESS] + args,
        timeout=timeout,
        quiet=quiet
    )


def ensure_connected():
    """Connect to the TV and verify its ADB state."""
    print(f"🔄 Connecting to Android TV at {TV_ADDRESS}...")

    output = run_adb_command(["connect", TV_ADDRESS])

    if output:
        print(output)

    devices = run_adb_command(["devices"])

    if devices is None:
        sys.exit("❌ Unable to retrieve the ADB device list.")

    for line in devices.splitlines()[1:]:
        fields = line.split()

        if fields and fields[0] == TV_ADDRESS:
            state = fields[1] if len(fields) > 1 else "unknown"

            if state == "device":
                print("✅ TV connected and authorized.")
                return

            if state == "unauthorized":
                sys.exit(
                    "❌ TV authorization required. Accept the debugging "
                    "prompt on your TV."
                )

            sys.exit(f"❌ TV is not ready. ADB state: {state}")

    sys.exit(
        "❌ TV not found. Check its IP, network, port, and debugging settings."
    )


def parse_timestamp(value):
    """Convert timestamps such as: 90, 90s, 1m30s, 1h2m3s, 01:30, 01:02:03."""
    value = str(value).strip().lower()

    if value.isdigit():
        return int(value)

    if re.fullmatch(r"\d+(?:\.\d+)?", value):
        return int(float(value))

    # Clock notation: MM:SS or HH:MM:SS
    if re.fullmatch(r"\d+:\d{1,2}(?::\d{1,2})?", value):
        parts = [int(part) for part in value.split(":")]

        if len(parts) == 2:
            minutes, seconds = parts
            if seconds >= 60:
                raise ValueError("Seconds in MM:SS must be below 60.")
            return minutes * 60 + seconds

        hours, minutes, seconds = parts
        if minutes >= 60 or seconds >= 60:
            raise ValueError("Minutes and seconds in HH:MM:SS must be below 60.")
        return hours * 3600 + minutes * 60 + seconds

    # Unit notation: 1h2m3s, 2m30s, 90s
    pattern = re.fullmatch(
        r"(?:(\d+)h)?(?:(\d+)m)?(?:(\d+(?:\.\d+)?)s)?",
        value
    )

    if pattern and any(part is not None for part in pattern.groups()):
        hours, minutes, seconds = pattern.groups()
        return int(
            float(hours or 0) * 3600
            + float(minutes or 0) * 60
            + float(seconds or 0)
        )

    raise ValueError(
        f"Invalid timestamp '{value}'. Try 90, 90s, 1m30s, or 01:30."
    )


def extract_video_info(value):
    """Extract a YouTube video ID and any timestamp embedded in its URL."""
    value = value.strip()

    if not value:
        raise ValueError("Video ID or URL cannot be empty.")

    if "://" not in value and not re.search(
        r"(youtube\.com|youtu\.be)", value, re.IGNORECASE
    ):
        video_id = value
        timestamp = None
    else:
        url = urlparse(
            value if "://" in value else f"https://{value}"
        )
        host = (url.hostname or "").lower()
        video_id = ""
        timestamp = None

        if host == "youtu.be" or host.endswith(".youtu.be"):
            video_id = url.path.strip("/").split("/")[0]

        elif host == "youtube.com" or host.endswith(".youtube.com"):
            if url.path == "/watch":
                video_id = parse_qs(url.query).get("v", [""])[0]
            else:
                parts = url.path.strip("/").split("/")
                if len(parts) >= 2 and parts[0] in (
                    "shorts", "embed", "live"
                ):
                    video_id = parts[1]
        else:
            raise ValueError("That does not appear to be a YouTube URL.")

        query = parse_qs(url.query)
        timestamp_value = (
            query.get("t", [None])[0]
            or query.get("start", [None])[0]
        )

        if timestamp_value is not None:
            timestamp = parse_timestamp(timestamp_value)

    if not re.fullmatch(r"[A-Za-z0-9_-]{11}", video_id):
        raise ValueError(
            "Invalid YouTube video ID. A standard video ID has 11 characters."
        )

    return video_id, timestamp


def is_youtube_installed():
    """Check whether the configured YouTube package exists on the TV."""
    result = adb([
        "shell", "pm", "path", YOUTUBE_PACKAGE
    ], quiet=True)

    return bool(result and "package:" in result)


def get_youtube_state():
    """Return (running, foreground)."""
    processes = adb(["shell", "ps", "-A"], quiet=True) or ""

    running = any(
        re.search(
            rf"(^|\s){re.escape(YOUTUBE_PACKAGE)}(?::\S+)?(?:\s|$)",
            line
        )
        for line in processes.splitlines()
    )

    activities = adb(
        ["shell", "dumpsys", "activity", "activities"],
        quiet=True
    ) or ""

    foreground = False

    for line in activities.splitlines():
        if any(marker in line for marker in (
            "mResumedActivity",
            "topResumedActivity",
            "ResumedActivity:"
        )):
            if YOUTUBE_PACKAGE in line:
                foreground = True
                break

    return running, foreground


def play_youtube_video(video_id, timestamp=None, press_enter=False, force_restart=False):
    """Open a video. Optionally force-restart to bypass stuck playback."""
    if not is_youtube_installed():
        print(f"❌ YouTube package not found: {YOUTUBE_PACKAGE}")
        print("   Check the package name using:")
        print(f"   adb -s {TV_ADDRESS} shell pm list packages | grep youtube")
        return False

    running, foreground = get_youtube_state()

    if force_restart:
        print("🔄 Force restart requested. YouTube will be restarted.")
    elif foreground:
        print("📺 YouTube is already in the foreground.")
        print("   Sending the video request to the existing app.")
    elif running:
        print("📺 YouTube is already running in the background.")
        print("   Opening the requested video without force-stopping it.")
    else:
        print("📺 YouTube is not running. Launching it.")

    params = {"v": video_id}

    if timestamp is not None:
        params["t"] = f"{timestamp}s"
        print(f"⏩ Requested start position: {timestamp} seconds")

    video_url = "https://www.youtube.com/watch?" + urlencode(params)

    print(f"🎬 Video: {video_id}")
    print(f"🔗 {video_url}")

    am_args = ["shell", "am", "start", "-W"]
    
    # If force_restart is true, we add the -S flag to kill the current app
    if force_restart:
        am_args.append("-S")

    # FIX: Wrap the URL in single quotes so the Android shell doesn't split it at the '&'
    am_args.extend([
        "-a", "android.intent.action.VIEW",
        "-d", f"'{video_url}'",
        "-p", YOUTUBE_PACKAGE
    ])

    output = adb(am_args, timeout=30)

    if output is None:
        print("❌ Failed to send the launch request.")
        return False

    print("\n📋 Android launch response:")
    print(output)

    if re.search(r"(^|\n)\s*(Error:|Exception)", output, re.IGNORECASE):
        print("❌ Android reported a launch error.")
        return False

    print("\n✅ Video launch request sent.")
    print("   Verify on the TV that playback starts at the requested position.")

    if press_enter:
        print(f"⏳ Waiting {PLAYBACK_DELAY} seconds before sending OK...")
        time.sleep(PLAYBACK_DELAY)

        result = adb([
            "shell", "input", "keyevent", "KEYCODE_ENTER"
        ])

        if result is not None:
            print("▶️ Sent the OK/Enter key.")
        else:
            print("⚠️ Failed to send the OK/Enter key.")

    return True


def main():
    parser = argparse.ArgumentParser(
        description="Play YouTube videos on Android TV through ADB."
    )

    parser.add_argument(
        "video",
        nargs="?",
        default="dQw4w9WgXcQ",
        help="YouTube video ID or URL"
    )

    parser.add_argument(
        "--start-at",
        metavar="TIME",
        help="Start position: seconds, 1m30s, or HH:MM:SS"
    )

    parser.add_argument(
        "--press-enter",
        action="store_true",
        help="Send OK/Enter after launching the video"
    )

    parser.add_argument(
        "--force-restart",
        action="store_true",
        help="Force YouTube to close and reopen if it refuses to switch videos"
    )

    args = parser.parse_args()

    try:
        video_id, url_timestamp = extract_video_info(args.video)

        timestamp = (
            parse_timestamp(args.start_at)
            if args.start_at is not None
            else url_timestamp
        )

    except ValueError as exc:
        parser.error(str(exc))

    if shutil.which("adb") is None:
        sys.exit("❌ ADB is missing from PATH. Install Android Platform Tools.")

    ensure_connected()

    success = play_youtube_video(
        video_id,
        timestamp=timestamp,
        press_enter=args.press_enter,
        force_restart=args.force_restart
    )

    if not success:
        sys.exit(1)


if __name__ == "__main__":
    main()