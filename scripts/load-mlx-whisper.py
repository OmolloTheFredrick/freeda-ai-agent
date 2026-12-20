import os
import sys
import threading
import time
from pathlib import Path

# Target cache directory
HF_CACHE = Path.home() / ".cache" / "huggingface" / "hub"
MODEL_REPO = "models--mlx-community--whisper-large-v3-turbo"

def get_dir_size(path: Path) -> int:
    total = 0
    try:
        for entry in os.scandir(path):
            if entry.is_file():
                total += entry.stat().st_size
            elif entry.is_dir():
                total += get_dir_size(Path(entry.path))
    except OSError:
        pass
    return total

def format_size(bytes: int) -> str:
    if bytes < 1024: return f"{bytes} B"
    if bytes < 1048576: return f"{bytes / 1024:.1f} KB"
    return f"{bytes / 1048576:.1f} MB"

def download_worker():
    """Runs the actual Hugging Face download in the background."""
    # We disable the default tqdm progress bars to keep the terminal clean
    os.environ["HF_HUB_DISABLE_PROGRESS_BARS"] = "1"
    
    import mlx_whisper
    
    # Use a built-in macOS sound file as a dummy input to trigger the download
    dummy_audio = "/System/Library/Sounds/Glass.aiff"
    
    try:
        mlx_whisper.transcribe(
            dummy_audio, 
            path_or_hf_repo="mlx-community/whisper-large-v3-turbo"
        )
    except Exception as e:
        print(f"\n\n[Error during download: {e}]")

def main():
    print("Preparing to download whisper-large-v3-turbo (~1.6 GB)...")
    print("The model will be saved to your Hugging Face cache.\n")
    
    # Start the download in a background thread
    t = threading.Thread(target=download_worker, daemon=True)
    t.start()
    
    spinner = ["⠋", "⠙", "⠹", "⠸", "⠼", "⠴", "⠦", "⠧", "⠇", "⠏"]
    i = 0
    
    start_time = time.time()
    last_size = 0
    speed = 0.0
    
    try:
        while t.is_alive():
            # Calculate cache size
            model_path = HF_CACHE / MODEL_REPO
            current_size = get_dir_size(model_path) if model_path.exists() else 0
            
            # Calculate speed (bytes per second)
            if current_size > last_size:
                speed = (current_size - last_size) / 0.5
                last_size = current_size
            
            # Build the status line
            sp = spinner[i % len(spinner)]
            size_str = format_size(current_size)
            speed_str = format_size(speed) + "/s" if speed > 0 else "connecting..."
            
            # Print the status line with a carriage return (\r) to overwrite
            sys.stdout.write(f"\r{sp}  Downloaded: {size_str:>10}   Speed: {speed_str:>12}   ")
            sys.stdout.flush()
            
            i += 1
            time.sleep(0.5)
            
    except KeyboardInterrupt:
        print("\nDownload cancelled by user.")
        sys.exit(0)
        
    # Clear the line and print success
    sys.stdout.write("\r" + " " * 60 + "\r")
    sys.stdout.write(f"✅ Download complete! ({format_size(last_size)} total)\n")
    
    elapsed = time.time() - start_time
    print(f"Took {elapsed:.1f} seconds.")

if __name__ == "__main__":
    main()
