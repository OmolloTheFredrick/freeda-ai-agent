"""Native PyClaw tools that drive Freeda's media players.

Wraps MediaHub from media_player.py so Freeda can:
    - play_music(query_or_url)   search YouTube (or use a URL) and play on the music player
    - play_video(query_or_url)   search YouTube (or use a URL) and play on the video player

Both tools return a short sentence plus the YouTube watch URL of what is playing,
so the model can echo it back to the user. Register them from agent.py:

    from media_tools import PlayMusicTool, PlayVideoTool
    ordered.extend([PlayMusicTool(), PlayVideoTool()])
"""
from __future__ import annotations

import json
from typing import Any, Dict

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.surfaces import media_player


class PlayMusicTool(BaseTool):
    @property
    def name(self) -> str:
        return "play_music"

    @property
    def description(self) -> str:
        return (
            "Play a song, album, or playlist on Freeda's music player. "
            "Accepts a free-text search ('lofi hip hop', 'Daft Punk - One More Time') "
            "or a direct YouTube / YouTube Music URL. Opens the music window if it "
            "is closed, searches YouTube with yt-dlp, extracts the playable stream, "
            "and starts playback. Returns a one-line confirmation with the YouTube "
            "watch URL. Use this (not play_video) for anything that is audio."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search terms (e.g. 'lofi hip hop') or a YouTube/YouTube Music URL.",
                },
            },
            "required": ["query"],
        }

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        query = str(arguments.get("query", "")).strip()
        if not query:
            return ToolResult.text("play_music: `query` is required.", is_error=True)
        try:
            reply = media_player.play_music(query)
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(f"play_music failed: {type(exc).__name__}: {exc}", is_error=True)
        return ToolResult.text(reply)


class PlayVideoTool(BaseTool):
    @property
    def name(self) -> str:
        return "play_video"

    @property
    def description(self) -> str:
        return (
            "Play a video on Freeda's video player. Accepts a free-text search "
            "('how to make sourdough', 'PyCon 2024 opening keynote') or a YouTube "
            "video / playlist URL. Opens the video window if it is closed, searches "
            "YouTube with yt-dlp, extracts the playable stream, and starts playback. "
            "Returns a one-line confirmation with the YouTube watch URL. Use this "
            "(not play_music) for anything that has video."
        )

    @property
    def parameters(self) -> Dict[str, Any]:
        return {
            "type": "object",
            "properties": {
                "query": {
                    "type": "string",
                    "description": "Search terms (e.g. 'cooking tutorial') or a YouTube URL.",
                },
            },
            "required": ["query"],
        }

    async def execute(self, tool_call_id: str, arguments: Dict[str, Any]) -> ToolResult:
        query = str(arguments.get("query", "")).strip()
        if not query:
            return ToolResult.text("play_video: `query` is required.", is_error=True)
        try:
            reply = media_player.play_video(query)
        except Exception as exc:  # noqa: BLE001
            return ToolResult.text(f"play_video failed: {type(exc).__name__}: {exc}", is_error=True)
        return ToolResult.text(reply)
