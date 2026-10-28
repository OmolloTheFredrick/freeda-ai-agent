"""Native PyClaw tools for Agent Reach.
Provides Freeda with direct access to YouTube transcripts, RSS, web reading, and deep research.
"""
from __future__ import annotations

import subprocess
import shlex
from typing import Any, Dict

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

# Find the agent-reach binary (installed via pipx or ~/.local/bin)
REACH_BIN = "agent-reach"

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

        try:
            # Agent Reach transcribe expects the URL as a positional argument
            result = subprocess.run(
                [REACH_BIN, "transcribe", url],
                capture_output=True, text=True, timeout=180
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "Unknown error").strip()
                return ToolResult.text(f"Transcription failed: {detail[:500]}", is_error=True)

            transcript = result.stdout.strip()
            if not transcript:
                return ToolResult.text("Transcription succeeded but returned no text.", is_error=True)

            # Truncate to avoid blowing up the context window
            if len(transcript) > 6000:
                transcript = transcript[:6000] + "\n\n...[truncated]"

            return ToolResult.text(f"Transcript for {url}:\n\n{transcript}")
        except Exception as exc:
            return ToolResult.text(f"Failed to run agent-reach: {type(exc).__name__}: {exc}", is_error=True)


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

        try:
            result = subprocess.run(
                [REACH_BIN, "format", url],
                capture_output=True, text=True, timeout=30
            )
            if result.returncode != 0:
                detail = (result.stderr or result.stdout or "Unknown error").strip()
                return ToolResult.text(f"Format failed: {detail[:500]}", is_error=True)

            content = result.stdout.strip()
            if len(content) > 8000:
                content = content[:8000] + "\n\n...[truncated]"

            return ToolResult.text(f"Content from {url}:\n\n{content}")
        except Exception as exc:
            return ToolResult.text(f"Failed to run agent-reach: {type(exc).__name__}: {exc}", is_error=True)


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
        try:
            result = subprocess.run(
                [REACH_BIN, "doctor"],
                capture_output=True, text=True, timeout=30
            )
            output = result.stdout.strip() or result.stderr.strip()
            # Strip ANSI colors for clean LLM parsing
            import re
            output = re.sub(r'\x1b\[[0-9;]*m', '', output)
            return ToolResult.text(f"Agent Reach Status:\n\n{output}")
        except Exception as exc:
            return ToolResult.text(f"Failed to run doctor: {exc}", is_error=True)
