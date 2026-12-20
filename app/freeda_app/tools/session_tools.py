"""Session summarisation and recall tools for Freeda.

Provides:
  session_summarise(session_id, model?)  - Uses a chosen model to compress a transcript.
  session_list()                          - Lists archived sessions.
  session_read(session_id)                - Loads a session summary.
  session_search(query)                   - Greps across all summaries.
"""
from __future__ import annotations

import json
import os
import re
import threading
import time
from pathlib import Path
from typing import Any, Dict, List, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

from freeda_app.runtime.session_summary_prompt import SUMMARISER_PROMPT

HOME = Path.home() / ".pyclaw"
SESSIONS_DIR = HOME / "freeda_sessions"
INDEX_FILE = SESSIONS_DIR / "index.md"
PYCLAW_SESSIONS = HOME / "sessions"
LOCK = threading.Lock()

SESSIONS_DIR.mkdir(parents=True, exist_ok=True)
if not INDEX_FILE.exists():
    INDEX_FILE.write_text("# Freeda Session Index\n\n_No sessions summarised yet._\n")


# ---------------------------------------------------------------------------
# Helpers
# ---------------------------------------------------------------------------
def _load_transcript(session_id: str) -> List[Dict[str, Any]]:
    """Load a PyClaw JSONL session transcript."""
    # PyClaw stores sessions as .jsonl in ~/.pyclaw/sessions/
    candidates = [
        PYCLAW_SESSIONS / f"{session_id}.jsonl",
        PYCLAW_SESSIONS / f"{session_id}.json",
        PYCLAW_SESSIONS / "freeda.jsonl",  # default
    ]
    for path in candidates:
        if path.exists():
            try:
                return [json.loads(line) for line in path.read_text().splitlines() if line.strip()]
            except Exception:
                continue
    return []


def _render_transcript(turns: List[Dict[str, Any]], max_chars: int = 24000) -> str:
    """Compress a transcript into a readable string, keeping first + last turns."""
    lines = []
    for t in turns:
        role = t.get("role", "?")
        content = t.get("content", "")
        if isinstance(content, list):
            content = " ".join(str(c.get("text", c)) for c in content if isinstance(c, dict))
        lines.append(f"[{role}] {content}")

    full = "\n\n".join(lines)
    if len(full) <= max_chars:
        return full

    # Keep first 4000 + last 20000 chars
    head = full[:4000]
    tail = full[-20000:]
    return f"{head}\n\n...[truncated {len(full) - 24000} chars]...\n\n{tail}"


def _update_index(session_id: str, summary: str) -> None:
    """Prepend a new line to the index."""
    first_line = ""
    for line in summary.splitlines():
        if line.strip() and not line.startswith("#"):
            first_line = line.strip()
            break
    entry = f"- `{time.strftime('%Y-%m-%d %H:%M')}` | `{session_id}` | {first_line[:80]}\n"
    
    with LOCK:
        text = INDEX_FILE.read_text()
        if session_id in text:
            # Already indexed
            return
        # Insert after the header line
        lines = text.splitlines()
        for i, line in enumerate(lines):
            if line.startswith("_No sessions"):
                lines[i] = entry.strip()
                break
            if line.startswith("#"):
                continue
            # Insert before the first existing entry
            if line.startswith("- "):
                lines.insert(i, entry.strip())
                break
        else:
            lines.append(entry.strip())
        INDEX_FILE.write_text("\n".join(lines) + "\n")


def _list_sessions() -> List[str]:
    """Return session IDs from the sessions directory (not the archive)."""
    ids = set()
    if PYCLAW_SESSIONS.exists():
        for p in PYCLAW_SESSIONS.glob("*.jsonl"):
            ids.add(p.stem)
    return sorted(ids)


# ---------------------------------------------------------------------------
# Tool 1: Session Summarise
# ---------------------------------------------------------------------------
class SessionSummariseTool(BaseTool):
    name = "session_summarise"
    description = (
        "Distil a completed session into a permanent Markdown summary. "
        "Use this at the end of a long task to capture decisions, constraints, "
        "and open questions so you can recall them tomorrow. "
        "Arguments: session_id (string, optional — defaults to current), model (string, optional)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "session_id": {"type": "string", "description": "PyClaw session ID to summarise."},
            "model": {"type": "string", "description": "Optional model override, e.g. 'tokenharbor deepseek-v4.1-flash:free'."},
        },
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        from freeda_app.runtime.local_qwen_client import LocalLMClient

        session_id = str(args.get("session_id", "")).strip()
        if not session_id:
            return ToolResult.text(
                "session_id is required. Use session_list to find a valid ID.", is_error=True
            )

        turns = _load_transcript(session_id)
        if not turns:
            return ToolResult.text(
                f"No transcript found for session '{session_id}'.", is_error=True
            )

        transcript = _render_transcript(turns)
        if len(turns) < 3:
            return ToolResult.text(
                f"Session '{session_id}' has only {len(turns)} turns. Nothing to summarise."
            )

        # Build the model client
        model_arg = str(args.get("model", "")).strip()
        if model_arg:
            # Parse "provider model" format
            parts = model_arg.split(None, 1)
            try:
                import subprocess
                cmd = ["pyclaw-use"] + parts
                result = subprocess.run(cmd, capture_output=True, text=True, timeout=30)
                if result.returncode != 0:
                    return ToolResult.text(
                        f"pyclaw-use failed: {result.stderr.strip()[:300]}", is_error=True
                    )
            except Exception as exc:
                return ToolResult.text(f"Model switch failed: {exc}", is_error=True)

        client = LocalLMClient()
        messages = [
            {"role": "system", "content": SUMMARISER_PROMPT},
            {"role": "user", "content": f"Session ID: {session_id}\n\nTranscript:\n\n{transcript}"},
        ]

        try:
            # Use chat_no_think for the summariser (no tools, fast, lean path).
            # Pin to the utility tier so a session summary never spends the
            # user's chat-mode tier.
            result = client.chat_no_think(messages, max_tokens=1500,
                                          tier="utility")
            summary = result["choices"][0]["message"].get("content", "").strip()
        except Exception as exc:
            return ToolResult.text(f"Summarisation failed: {type(exc).__name__}: {exc}", is_error=True)

        if not summary:
            return ToolResult.text("Summariser returned empty output.", is_error=True)

        # Validate: must contain at least one header or the NO_FINDINGS sentinel
        if "NO_FINDINGS" not in summary and not re.search(r"^## (Summary|Decisions|Constraints)", summary, re.MULTILINE):
            # Retry once with a stronger nudge
            messages.append({"role": "user", "content": "Return only the Markdown sections as specified."})
            try:
                result = client.chat_no_think(messages, max_tokens=1500,
                                              tier="utility")
                summary = result["choices"][0]["message"].get("content", "").strip()
            except Exception:
                pass

        # Write the summary file
        out_path = SESSIONS_DIR / f"{session_id}.md"
        header = f"# Session {session_id}\n\n_Summarised: {time.strftime('%Y-%m-%d %H:%M')}_\n\n"
        out_path.write_text(header + summary)

        # Update the index
        _update_index(session_id, summary)

        # Count findings for the confirmation message
        sections = len(re.findall(r"^## ", summary, re.MULTILINE))
        return ToolResult.text(
            f"Summarised {len(turns)} turns into {sections} sections.\n"
            f"Saved to: {out_path}\n"
            f"Preview:\n\n{summary[:400]}..."
        )


# ---------------------------------------------------------------------------
# Tool 2: Session List
# ---------------------------------------------------------------------------
class SessionListTool(BaseTool):
    name = "session_list"
    description = (
        "List all archived sessions. Use this to recall what you did yesterday or "
        "to find a specific session ID for session_read."
    )
    parameters = {"type": "object", "properties": {}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        archived = sorted(SESSIONS_DIR.glob("*.md"))
        archived = [p for p in archived if p.name != "index.md"]

        if not archived:
            return ToolResult.text("(no archived sessions yet)")

        lines = [f"Archived sessions ({len(archived)}):\n"]
        for p in archived[-15:]:  # last 15
            mtime = time.strftime("%Y-%m-%d %H:%M", time.localtime(p.stat().st_mtime))
            preview = ""
            try:
                for line in p.read_text().splitlines():
                    if line.strip() and not line.startswith("#") and not line.startswith("_"):
                        preview = line.strip()[:60]
                        break
            except OSError:
                pass
            lines.append(f"- `{p.stem}` ({mtime}) — {preview}")

        return ToolResult.text("\n".join(lines))


# ---------------------------------------------------------------------------
# Tool 3: Session Read
# ---------------------------------------------------------------------------
class SessionReadTool(BaseTool):
    name = "session_read"
    description = (
        "Read the full summary of a specific session. "
        "Arguments: session_id (string, required)."
    )
    parameters = {
        "type": "object",
        "properties": {"session_id": {"type": "string"}},
        "required": ["session_id"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        session_id = str(args.get("session_id", "")).strip()
        if not session_id:
            return ToolResult.text("session_id is required", is_error=True)

        path = SESSIONS_DIR / f"{session_id}.md"
        if not path.exists():
            return ToolResult.text(
                f"No summary for '{session_id}'. Use session_list to see what's available.",
                is_error=True,
            )
        try:
            return ToolResult.text(path.read_text())
        except OSError as exc:
            return ToolResult.text(f"Could not read: {exc}", is_error=True)


# ---------------------------------------------------------------------------
# Tool 4: Session Search (grep across all summaries)
# ---------------------------------------------------------------------------
class SessionSearchTool(BaseTool):
    name = "session_search"
    description = (
        "Search across all archived session summaries for a keyword or phrase. "
        "Use this when the user asks 'did we ever figure out X' or 'what did we do about Y'. "
        "Arguments: query (string, required)."
    )
    parameters = {
        "type": "object",
        "properties": {"query": {"type": "string"}},
        "required": ["query"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        query = str(args.get("query", "")).strip()
        if not query:
            return ToolResult.text("query is required", is_error=True)

        lower = query.lower()
        hits: List[str] = []

        for path in sorted(SESSIONS_DIR.glob("*.md")):
            if path.name == "index.md":
                continue
            try:
                text = path.read_text()
            except OSError:
                continue
            if lower not in text.lower():
                continue
            # Grab the matching line(s)
            matching = [line.strip() for line in text.splitlines() if lower in line.lower()][:3]
            hits.append(f"**{path.stem}**:")
            for m in matching:
                hits.append(f"  > {m[:200]}")

        if not hits:
            return ToolResult.text(f"No matches for '{query}' in session archive.")
        return ToolResult.text(f"Found in {len([h for h in hits if h.startswith('**')])} session(s):\n\n" + "\n".join(hits))
