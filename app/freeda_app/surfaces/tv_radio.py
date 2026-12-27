import subprocess
import sys
import shutil
import time

# ==========================================
# CONFIGURATION
# ==========================================
TV_ADDRESS = "192.168.1.5:5555"
LOCAL_IP = "192.168.1.2" 
LOCAL_PORT = "8080"

STREAMS = {
    "kiss": "https://kiss100fm-atunwadigital.streamguys1.com/kiss100fm",
    "nrg":  "https://uksouth.streaming.broadcast.radio/nrg",
}

STATION_LABELS = {
    "kiss": "Kiss 100 (100.3 FM Nairobi)",
    "nrg":  "NRG Radio (97.1 FM Nairobi)",
}

DEFAULT_STATION = "kiss"
TARGET_PACKAGE = "org.videolan.vlc"

def run_adb(args, timeout=15, quiet=False):
    command = ["adb", "-s", TV_ADDRESS] + args
    try:
        result = subprocess.run(command, capture_output=True, text=True, timeout=timeout)
        if result.returncode != 0 and not quiet:
            print(f"❌ ADB Error: {result.stderr.strip()}")
            return None
        return result.stdout.strip()
    except subprocess.TimeoutExpired:
        return None

def is_installed(package):
    result = run_adb(["shell", "pm", "path", package], quiet=True)
    return bool(result and "package:" in result)

def main():
    station = (sys.argv[1] if len(sys.argv) > 1 else DEFAULT_STATION).strip().lower()

    if station not in STREAMS:
        print(f"Unknown station '{station}'. Choose one of: {', '.join(STREAMS)}")
        sys.exit(1)

    stream_url = STREAMS[station]
    label = STATION_LABELS[station]

    if shutil.which("ffmpeg") is None or shutil.which("adb") is None:
        print("❌ ffmpeg or adb not found. Please install them first.")
        sys.exit(1)

    print(f"🔄 Checking connection to {TV_ADDRESS}...")
    run_adb(["connect", TV_ADDRESS])

    # Check if VLC is installed
    if not is_installed(TARGET_PACKAGE):
        print("\n❌ VLC is not installed on your TV.")
        print("Please install it by running this command in your terminal:")
        print("\n   adb -s 192.168.1.5:5555 install -g https://get.videolan.org/vlc-android/3.5.4/VLC-Android-3.5.4-arm64-v8a.apk")
        print("\n(Once VLC is installed, run this script again).")
        sys.exit(1)

    # 1. Start ffmpeg on your Mac
    local_url = f"http://{LOCAL_IP}:{LOCAL_PORT}/stream.mp3"
    print(f"\n📻 Starting local stream on {local_url} ...")
    
    ffmpeg_cmd = [
        "ffmpeg", "-re", "-i", stream_url, 
        "-c:a", "mp3", "-f", "mp3", 
        "-listen", "1", local_url
    ]
    
    ffmpeg_process = subprocess.Popen(ffmpeg_cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    try:
        time.sleep(3) 

        print(f"📺 Sending {label} to VLC on the TV...")
        
        # 2. Force the TV to open the local HTTP stream in VLC
        am_args = [
            "shell", "am", "start", "-W", "-S",
            "-a", "android.intent.action.VIEW",
            "-d", f"'{local_url}'",
            "-p", TARGET_PACKAGE
        ]

        output = run_adb(am_args, timeout=30)

        if output and ("Error" in output or "Exception" in output):
            print(f"⚠️ TV returned an error:\n{output}")
        else:
            print("\n✅ Command sent! VLC should launch and play the audio.")
            print("   Press Ctrl+C to stop the stream.")
            
        # Keep the script running so ffmpeg stays alive
        while True:
            time.sleep(1)

    except KeyboardInterrupt:
        print("\n\nStopping stream...")
    finally:
        ffmpeg_process.terminate()
        ffmpeg_process.wait()

if __name__ == "__main__":
    main()