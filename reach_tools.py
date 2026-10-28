"""Native PyClaw tools for Agent Reach.

Provides Freeda with direct access to YouTube transcripts, RSS, web reading,
and deep research.

The CLI is resolved to an absolute path because Freeda is often launched from
Finder/launchd, which hands it a minimal ``PATH`` that omits ``~/.local/bin``.
Child processes get that directory prepended too, so the helpers agent-reach
spawns (yt-dlp, etc.) are found as well.

Each call runs in a worker thread: ``subprocess.run`` can block for minutes and
must not stall the agent's event loop.
"""
from __future__ import annotations

import asyncio
import os
import re
import shutil
import subprocess
from pathlib import Path
from typing import Dict, List, Optional, Tuple

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

REACH_NAME = "agent-reach"

_ANSI_RE = re.compile(r"\x1b\[[0-9;]*m")
_BIN_CACHE: Optional[str] = None

_MISSING = (
    "agent-reach is not installed, or not in a location Freeda can find. "
    "Install it (pipx install agent-reach) or check `agent-reach doctor` "
    "from a terminal."
)


# ---------------------------------------------------------------------------
# Binary discovery
# ---------------------------------------------------------------------------
def _candidates() -> List[Path]:
    home = Path.home()
    return [
        home / ".local" / "bin" / REACH_NAME,
        home / ".local" / "pipx" / "venvs" / REACH_NAME / "bin" / REACH_NAME,
    ]


def reach_bin() -> Optional[str]:
    """Absolute path to the agent-reach CLI, or None when it is missing.

    ``shutil.which`` covers a normal shell; the explicit candidates cover a
    GUI launch. Only a successful lookup is cached, so installing the CLI
    while Freeda is running is still picked up.
    """
    global _BIN_CACHE
    if _BIN_CACHE and os.access(_BIN_CACHE, os.X_OK):
        return _BIN_CACHE

    found = shutil.which(REACH_NAME)
    if not found:
        for candidate in _candidates():
            if candidate.is_file() and os.access(candidate, os.X_OK):
                found = str(candidate)
                break

    _BIN_CACHE = found or None
    return _BIN_CACHE


def _child_env(binary: str) -> Dict[str, str]:
    """Environment for the child with the CLI's directory on PATH."""
    env = os.environ.copy()
    current = env.get("PATH", "")
    seen = set(filter(None, current.split(os.pathsep)))
    for extra in (str(Path(binary).parent), str(Path.home() / ".local" / "bin")):
        if extra and extra not in seen:
            current = extra + os.pathsep + current if current else extra
            seen.add(extra)
    env["PATH"] = current
    return env


# ---------------------------------------------------------------------------
# Execution helpers
# ---------------------------------------------------------------------------
def _run(args: List[str], timeout: float, env: Dict[str, str]) -> Tuple[int, str, str]:
    result = subprocess.run(
        args, capture_output=True, text=True, timeout=timeout, check=False, env=env,
    )
    return result.returncode, result.stdout or "", result.stderr or ""


async def _call_reach(
    args: List[str], timeout: float,
) -> Tuple[Optional[Tuple[int, str, str]], Optional[ToolResult]]:
    """Run agent-reach off the event loop.

    Returns ``((rc, stdout, stderr), None)`` or ``(None, error_result)``.
    """
    binary = reach_bin()
    if binary is None:
        return None, ToolResult.text(_MISSING, is_error=True)
    command = [binary, *args]
    try:
        # subprocess.run is blocking; keep it off the agent's event loop.
        return await asyncio.to_thread(_run, command, timeout, _child_env(binary)), None
    except subprocess.TimeoutExpired:
        return None, ToolResult.text(
            f"agent-reach {args[0]} timed out after {timeout:.0f}s", is_error=True
        )
    except Exception as exc:
        return None, ToolResult.text(
            f"Failed to run agent-reach: {type(exc).__name__}: {exc}", is_error=True
        )


def _clean(text: str) -> str:
    return _ANSI_RE.sub("", text).strip()


# ---------------------------------------------------------------------------
# Tool 1: Transcribe (YouTube / Audio)
# ---------------------------------------------------------------------------
class ReachTranscribeTool(BaseTool):
    name = "agent_reach_transcribe"
    description = (
        "Transcribe a YouTube video, podcast, or local audio file using Agent Reach. "
        "Use this when the user asks to summarize a video, get a transcript, or listen to a URL. "
        "Arguments: url (string, required)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The YouTube URL or local audio file path."},
        },
        "required": ["url"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        url = str(args.get("url", "")).strip()
        if not url:
            return ToolResult.text("url is required", is_error=True)

        # Agent Reach transcribe expects the URL as a positional argument
        outcome, failure = await _call_reach(["transcribe", url], 180)
        if failure is not None:
            return failure

        returncode, stdout, stderr = outcome
        if returncode != 0:
            detail = (stderr or stdout or "Unknown error").strip()
            return ToolResult.text(f"Transcription failed: {detail[:500]}", is_error=True)

        transcript = _clean(stdout)
        if not transcript:
            return ToolResult.text("Transcription succeeded but returned no text.", is_error=True)

        # Truncate to avoid blowing up the context window
        if len(transcript) > 6000:
            transcript = transcript[:6000] + "\n\n...[truncated]"

        return ToolResult.text(f"Transcript for {url}:\n\n{transcript}")


# ---------------------------------------------------------------------------
# Tool 2: Format (Extract clean text from social media / web)
# ---------------------------------------------------------------------------
class ReachFormatTool(BaseTool):
    name = "agent_reach_summarize"
    description = (
        "Fetch and format the content of a webpage, Twitter thread, Reddit post, or RSS feed "
        "into clean Markdown using Agent Reach. "
        "Use this for reading articles or social media links. "
        "Arguments: url (string, required)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "url": {"type": "string", "description": "The URL to fetch and format."},
        },
        "required": ["url"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        url = str(args.get("url", "")).strip()
        if not url:
            return ToolResult.text("url is required", is_error=True)

        outcome, failure = await _call_reach(["format", url], 30)
        if failure is not None:
            return failure

        returncode, stdout, stderr = outcome
        if returncode != 0:
            detail = (stderr or stdout or "Unknown error").strip()
            return ToolResult.text(f"Format failed: {detail[:500]}", is_error=True)

        content = _clean(stdout)
        if not content:
            return ToolResult.text("Format succeeded but returned no content.", is_error=True)

        if len(content) > 8000:
            content = content[:8000] + "\n\n...[truncated]"

        return ToolResult.text(f"Content from {url}:\n\n{content}")


# ---------------------------------------------------------------------------
# Tool 3: Check Status (Doctor)
# ---------------------------------------------------------------------------
class ReachDoctorTool(BaseTool):
    name = "agent_reach_doctor"
    description = (
        "Check the status of your Agent Reach channels (GitHub, YouTube, V2EX, RSS, Exa, etc). "
        "Use this if a search or transcription is failing, or if the user asks what internet "
        "access you have."
    )
    parameters = {
        "type": "object",
        "properties": {},
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        outcome, failure = await _call_reach(["doctor"], 30)
        if failure is not None:
            return failure

        returncode, stdout, stderr = outcome
        output = _clean(stdout or stderr)
        if returncode != 0:
            detail = output[:2000] or "no output"
            return ToolResult.text(
                f"Agent Reach doctor failed (exit {returncode}):\n\n{detail}",
                is_error=True,
            )
        if not output:
            return ToolResult.text("Agent Reach doctor returned no output.", is_error=True)

        return ToolResult.text(f"Agent Reach Status:\n\n{output[:4000]}")