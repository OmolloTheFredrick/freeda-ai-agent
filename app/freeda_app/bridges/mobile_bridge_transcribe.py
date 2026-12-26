"""Mobile dictation transcription for the mobile bridge.

Extracted from ``mobile_bridge`` — the ASR worker lookup and the audio
transcription entry point."""
from __future__ import annotations

import asyncio
import tempfile
import shutil
import base64
import json
import os
import re
import signal
import subprocess
import sys
import threading
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Optional


def _mb():
    """The mobile_bridge facade, lazily — module state and cross-leaf names
    resolve through it, so monkeypatching the facade keeps working."""
    import sys as _sys
    return _sys.modules.get("freeda_app.bridges.mobile_bridge") or _sys.modules.get("mobile_bridge") or __import__("freeda_app.bridges.mobile_bridge", fromlist=["x"])

def _find_asr_python() -> str:
    global _asr_python
    if _asr_python:
        return _asr_python

    candidates = [
        os.environ.get("FREEDA_ASR_PYTHON"),
        sys.executable,
        shutil.which("python3"),
        "/usr/bin/python3",
    ]
    seen = set()
    for candidate in candidates:
        if not candidate or candidate in seen:
            continue
        seen.add(candidate)
        try:
            probe = subprocess.run(
                [candidate, "-c", "import faster_whisper"],
                capture_output=True,
                timeout=20,
            )
        except (OSError, subprocess.SubprocessError):
            continue
        if probe.returncode == 0:
            _asr_python = candidate
            _mb().log(f"ASR interpreter: {candidate}")
            return candidate

    _asr_python = sys.executable
    _mb().log("WARNING: no interpreter with faster-whisper found; voice input will fail.")
    return _asr_python


def transcribe_mobile_audio(audio_base64: str, audio_format: str = "m4a") -> str:
    _mb().log(f"transcribe_mobile_audio: base64 len={len(audio_base64)}, format={audio_format}")
    if not audio_base64:
        raise ValueError("empty audio payload")
    try:
        raw = base64.b64decode(audio_base64, validate=True)
    except Exception as exc:
        raise ValueError("invalid base64 audio payload") from exc
    _mb().log(f"transcribe_mobile_audio: decoded {len(raw)} bytes")
    if not raw:
        raise ValueError("empty audio payload")
    if len(raw) > 15 * 1024 * 1024:
        raise ValueError("audio payload too large")

    suffix = "." + "".join(c for c in audio_format.lower() if c.isalnum())[:8] or ".m4a"
    fd, path = tempfile.mkstemp(suffix=suffix)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(raw)
        with _mb().ASR_LOCK:
            _mb().log(f"transcribe_mobile_audio: calling ASR worker on {path}")
            proc = subprocess.run(
                [_find_asr_python(), str(_mb().ASR_WORKER), path],
                capture_output=True,
                text=True,
                timeout=180,
            )
        _mb().log(f"transcribe_mobile_audio: ASR exit={proc.returncode}, stdout={proc.stdout[:100]!r}, stderr={proc.stderr[:200]!r}")
        if proc.returncode != 0:
            detail = (proc.stderr or proc.stdout or "transcription failed").strip()
            raise RuntimeError(detail[-500:])
        return proc.stdout.strip()
    finally:
        try:
            os.unlink(path)
        except OSError:
            pass



