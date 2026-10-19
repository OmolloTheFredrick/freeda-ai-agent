# TechCrunch + Qwen desktop widget

A small ISKG desktop window that fetches TechCrunch RSS, summarizes article excerpts with a local Qwen model served by LM Studio, caches summaries, and refreshes every 30 minutes.

## Requirements

- macOS with Python 3.12 and a virtual environment
- ISKG 0.4.12
- LM Studio with Qwen loaded and the local server enabled (default port 1234)

## Install

From this folder, activate your existing virtual environment and run:

```bash
source .venv/bin/activate
python -m pip install -r requirements.txt
```

## Start LM Studio

In LM Studio, load Qwen and enable the local server in the Developer tab. The default API URL is `http://127.0.0.1:1234/v1`.

Check the model IDs exposed by the server:

```bash
curl -s http://127.0.0.1:1234/v1/models
```

The client starts with `qwen/qwen3.5-9b`. If LM Studio reports a different ID, the client logs the mismatch and uses the configured model ID. Set `FREEDA_LOCAL_BASE_URL` or `FREEDA_LOCAL_MODEL` to override the local endpoint and model. These settings apply to the direct route and all one-shot summary requests, independently of PyClaw's selected provider.

## Run

```bash
python main.py
```

Click an article headline to open the story in your browser. Use **Refresh now** to fetch early. Article summaries are cached in `~/Library/Caches/TechCrunchQwenWidget/summaries.json`.

## Notes

- ISKG creates a normal desktop application window. This is not a native macOS Notification Center widget.
- The direct route and news summaries use local LM Studio. PyClaw routes can use configured providers.
- For eligible PyClaw payment/quota errors or OpenCode CLI failures, the client can switch providers with `~/.pyclaw/pyclaw-use` in this order: TokenHarbor → OpenCode → OpenRouter → LM Studio. Configure each provider with PyClaw before relying on fallback. Set `FREEDA_NO_FALLBACK=1` to disable automatic switching.
- If RSS is available but LM Studio is not, article excerpts are shown as a fallback.
- Closing the window stops the app; it is not configured to launch at login.
