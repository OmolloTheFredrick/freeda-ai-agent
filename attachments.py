"""Prompt attachments shared by the workspace, the session index and agent.py.

Attachments travel inside the user message as a trailing block, so every
transcript that stores the prompt text (Freeda sessions, OpenCode history)
keeps them without a schema change:

    <attachments>
    <file name="a.png" mime="image/png" size="1234" path="/abs/a.png"/>
    <file name="b.py" mime="text/x-python" size="88" path="/abs/b.py">
    ...text content, for models that cannot open files...
    </file>
    </attachments>

The UI hides the block and draws chips instead; the OpenCode runner turns
each ``path`` into a native ``--file`` attachment.
"""

from __future__ import annotations

import base64
import datetime as _dt
import html
import mimetypes
import os
import re
import uuid
from pathlib import Path
from typing import Any, Iterable

STAGING_DIR = Path(os.environ.get("FREEDA_ATTACHMENTS_DIR")
                   or (Path.home() / ".freeda" / "attachments"))
MAX_STAGE_BYTES = 25 * 1024 * 1024
MAX_PREVIEW_BYTES = 12 * 1024 * 1024
MAX_INLINE_FILE = 64 * 1024
MAX_INLINE_TOTAL = 160 * 1024

BLOCK_RE = re.compile(r"\s*<attachments>\n(.*?)\n?</attachments>\s*$", re.S)
FILE_RE = re.compile(r'<file\b([^>]*?)(?:/>|>\n?(.*?)\n?</file>)', re.S)
ATTR_RE = re.compile(r'(\w+)="([^"]*)"')

_TEXT_EXTS = {
    ".txt", ".md", ".py", ".js", ".ts", ".tsx", ".jsx", ".json", ".yaml", ".yml",
    ".toml", ".ini", ".cfg", ".csv", ".tsv", ".html", ".css", ".scss", ".sh",
    ".zsh", ".bash", ".go", ".rs", ".java", ".kt", ".swift", ".c", ".h", ".cpp",
    ".hpp", ".rb", ".php", ".sql", ".xml", ".log", ".env", ".lua", ".r", ".m",
}


def guess_mime(name: str) -> str:
    mime = mimetypes.guess_type(name)[0]
    if mime:
        return mime
    return "text/plain" if Path(name).suffix.lower() in _TEXT_EXTS else "application/octet-stream"


def is_text(path: Path, mime: str) -> bool:
    if mime.startswith("text/") or mime in {"application/json", "application/xml",
                                            "application/javascript", "application/x-sh"}:
        return True
    if path.suffix.lower() in _TEXT_EXTS:
        return True
    try:
        with path.open("rb") as fh:
            head = fh.read(4096)
        head.decode("utf-8")
        return b"\x00" not in head
    except Exception:
        return False


def describe(path: str | os.PathLike[str]) -> dict[str, Any]:
    """Metadata for one file on disk, as the composer and history chips use it."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"Not a file: {p}")
    p = p.resolve()
    return {"name": p.name, "path": str(p), "mime": guess_mime(p.name),
            "size": p.stat().st_size}


def stage(name: str, data_b64: str, mime: str = "") -> dict[str, Any]:
    """Save pasted or dropped bytes so the model (and history) can find them."""
    raw = base64.b64decode(data_b64.split(",", 1)[-1], validate=False)
    if len(raw) > MAX_STAGE_BYTES:
        raise ValueError(f"{name or 'attachment'} is larger than "
                         f"{MAX_STAGE_BYTES // (1024 * 1024)} MB")
    safe = re.sub(r"[^\w.\- ]+", "_", Path(name or "").name).strip(" .") or "pasted"
    if "." not in safe and mime:
        safe += mimetypes.guess_extension(mime) or ""
    folder = STAGING_DIR / _dt.date.today().isoformat()
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / f"{uuid.uuid4().hex[:8]}-{safe}"
    target.write_bytes(raw)
    meta = describe(target)
    meta["name"] = safe
    if mime:
        meta["mime"] = mime
    return meta


def preview(path: str) -> dict[str, Any]:
    """An image file as a data URL for history thumbnails."""
    p = Path(path).expanduser()
    mime = guess_mime(p.name)
    if not mime.startswith("image/"):
        raise ValueError("Only images can be previewed.")
    if not p.is_file():
        raise FileNotFoundError(f"{p} is no longer on disk")
    if p.stat().st_size > MAX_PREVIEW_BYTES:
        raise ValueError("Image is too large to preview.")
    data = base64.b64encode(p.read_bytes()).decode("ascii")
    return {"mime": mime, "url": f"data:{mime};base64,{data}"}


def _attr(value: Any) -> str:
    return html.escape(str(value), quote=True)


def format_block(files: Iterable[dict[str, Any]], inline_text: bool) -> str:
    """The trailing block for a prompt. ``inline_text`` embeds small text files."""
    lines: list[str] = []
    budget = MAX_INLINE_TOTAL
    for meta in files:
        path = str(meta.get("path") or "")
        if not path:
            continue
        name = str(meta.get("name") or Path(path).name)
        mime = str(meta.get("mime") or guess_mime(name))
        size = int(meta.get("size") or 0)
        attrs = (f'name="{_attr(name)}" mime="{_attr(mime)}" '
                 f'size="{size}" path="{_attr(path)}"')
        body = ""
        p = Path(path)
        if inline_text and budget > 0 and p.is_file() and is_text(p, mime):
            limit = min(MAX_INLINE_FILE, budget)
            with p.open("rb") as fh:
                chunk = fh.read(limit + 1)
            text = chunk[:limit].decode("utf-8", "replace").replace("</file>", "</ file>")
            budget -= len(text)
            if len(chunk) > limit:
                attrs += ' truncated="1"'
            body = text
        lines.append(f"<file {attrs}>\n{body}\n</file>" if body else f"<file {attrs}/>")
    return "\n\n<attachments>\n" + "\n".join(lines) + "\n</attachments>" if lines else ""


def split(text: str) -> tuple[str, list[dict[str, Any]]]:
    """Separate a prompt into its visible text and its attachment metadata."""
    if not isinstance(text, str) or "<attachments>" not in text:
        return text, []
    match = BLOCK_RE.search(text)
    if not match:
        return text, []
    files: list[dict[str, Any]] = []
    for attrs, _body in FILE_RE.findall(match.group(1)):
        meta = {k: html.unescape(v) for k, v in ATTR_RE.findall(attrs)}
        if meta.get("path") or meta.get("name"):
            try:
                meta["size"] = int(meta.get("size") or 0)
            except ValueError:
                meta["size"] = 0
            files.append(meta)
    return text[:match.start()].rstrip(), files


def strip(text: str) -> str:
    return split(text)[0]
