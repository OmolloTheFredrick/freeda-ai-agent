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

The UI hides the block and draws chips instead; the code agents turn each
``path`` into a native attachment, and chat/plan/work turns send images as
image parts (``image_parts``) and inline text from PDFs and Office files.
"""

from __future__ import annotations

import base64
import datetime as _dt
import html
import json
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


# -- what text-only and vision models can read -------------------------------

_VISION_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".heic", ".heif", ".bmp", ".tif", ".tiff"}
_SENDABLE_MIMES = {"image/png", "image/jpeg", "image/gif", "image/webp"}
MAX_VISION_SIDE = 2048
MAX_VISION_BYTES = 4 * 1024 * 1024
MAX_VISION_IMAGES = 8


def is_vision_image(meta: dict[str, Any]) -> bool:
    """A raster image a vision model can look at (SVG is read as text instead)."""
    path = str(meta.get("path") or "")
    return Path(path).suffix.lower() in _VISION_EXTS and Path(path).is_file()


def _jpeg_bytes(p: Path) -> bytes:
    """``p`` re-encoded as a JPEG no larger than MAX_VISION_SIDE."""
    import io
    try:
        from PIL import Image, ImageOps

        with Image.open(p) as im:
            im = ImageOps.exif_transpose(im)
            im.thumbnail((MAX_VISION_SIDE, MAX_VISION_SIDE))
            if im.mode not in ("RGB", "L"):
                im = im.convert("RGB")
            out = io.BytesIO()
            im.save(out, "JPEG", quality=85)
            return out.getvalue()
    except Exception:
        # Pillow cannot open HEIC without a plugin; macOS's sips can.
        import shutil
        import subprocess
        import tempfile

        if not shutil.which("sips"):
            raise
        with tempfile.TemporaryDirectory() as tmp:
            target = Path(tmp) / "image.jpg"
            subprocess.run(["sips", "-s", "format", "jpeg", "-Z", str(MAX_VISION_SIDE),
                            str(p), "--out", str(target)],
                           capture_output=True, timeout=30, check=False)
            if not target.is_file():
                raise
            return target.read_bytes()


def image_data_url(path: str) -> str:
    """An attached image as a data URL in a format and size every vision API takes."""
    p = Path(path)
    mime = guess_mime(p.name)
    raw = p.read_bytes() if mime in _SENDABLE_MIMES else b""
    if raw and len(raw) <= MAX_VISION_BYTES:
        try:
            from PIL import Image

            with Image.open(p) as im:  # reads only the header
                if max(im.size) > MAX_VISION_SIDE:
                    raw = b""
        except Exception:
            pass
    if not raw or len(raw) > MAX_VISION_BYTES:
        raw, mime = _jpeg_bytes(p), "image/jpeg"
    return f"data:{mime};base64,{base64.b64encode(raw).decode('ascii')}"


def image_parts(files: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """OpenAI-style ``image_url`` content parts for the attached images."""
    parts: list[dict[str, Any]] = []
    for meta in files:
        if len(parts) >= MAX_VISION_IMAGES:
            break
        if not is_vision_image(meta):
            continue
        try:
            parts.append({"type": "image_url",
                          "image_url": {"url": image_data_url(str(meta["path"]))}})
        except Exception as exc:  # noqa: BLE001 - an unreadable image stays a path
            print(f"[attachments] could not prepare {meta.get('path')}: {exc}", flush=True)
    return parts


def _xml_text(data: bytes, para_tags: tuple[str, ...]) -> str:
    text = data.decode("utf-8", "replace")
    for tag in para_tags:
        text = text.replace(f"</{tag}>", "\n")
    return html.unescape(re.sub(r"<[^>]+>", "", text))


def extract_text(path: Path, mime: str, limit: int = MAX_INLINE_FILE) -> str:
    """Readable text from PDFs and Office files, for models that cannot open them."""
    ext = path.suffix.lower()
    try:
        if ext == ".pdf" or mime == "application/pdf":
            try:
                from Quartz import PDFDocument  # macOS: PDFKit via pyobjc
                from Foundation import NSURL

                doc = PDFDocument.alloc().initWithURL_(NSURL.fileURLWithPath_(str(path)))
                return str(doc.string() or "")[:limit] if doc is not None else ""
            except ImportError:
                from pypdf import PdfReader

                out = ""
                for page in PdfReader(str(path)).pages:
                    out += (page.extract_text() or "") + "\n"
                    if len(out) >= limit:
                        break
                return out[:limit]
        if ext in {".docx", ".pptx", ".xlsx"}:
            import zipfile

            with zipfile.ZipFile(path) as zf:
                if ext == ".docx":
                    names = ["word/document.xml"]
                elif ext == ".pptx":
                    names = sorted((n for n in zf.namelist()
                                    if re.match(r"ppt/slides/slide\d+\.xml$", n)),
                                   key=lambda n: int(re.findall(r"\d+", n)[-1]))
                else:
                    names = ["xl/sharedStrings.xml"] if "xl/sharedStrings.xml" in zf.namelist() else []
                out = ""
                for name in names:
                    out += _xml_text(zf.read(name), ("w:p", "a:p", "si")).strip() + "\n\n"
                    if len(out) >= limit:
                        break
                return out.strip()[:limit]
    except Exception as exc:  # noqa: BLE001 - unreadable files stay a path
        print(f"[attachments] could not read {path.name}: {exc}", flush=True)
    return ""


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
        elif inline_text and budget > 0 and p.is_file():
            limit = min(MAX_INLINE_FILE, budget)
            text = extract_text(p, mime, limit + 1)
            if text.strip():
                attrs += ' extracted="1"' + (' truncated="1"' if len(text) > limit else "")
                body = text[:limit].replace("</file>", "</ file>")
                budget -= len(body)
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


# -- file dialog -------------------------------------------------------------
# The workspace draws its own file picker; these helpers feed it.

RECENT_FILE = STAGING_DIR / "recent.json"
THUMB_DIR = Path(os.environ.get("FREEDA_THUMB_DIR")
                 or (Path.home() / ".freeda" / "cache" / "thumbs"))
MAX_LIST = 3000
MAX_RECENT = 60
MAX_TEXT_PREVIEW = 4096

_KINDS = {
    ".py": "Python source", ".js": "JavaScript", ".ts": "TypeScript", ".tsx": "TypeScript JSX",
    ".jsx": "JavaScript JSX", ".json": "JSON", ".md": "Markdown", ".txt": "Plain text",
    ".html": "HTML document", ".css": "Stylesheet", ".yaml": "YAML", ".yml": "YAML",
    ".toml": "TOML", ".sh": "Shell script", ".go": "Go source", ".rs": "Rust source",
    ".swift": "Swift source", ".java": "Java source", ".c": "C source", ".h": "C header",
    ".cpp": "C++ source", ".rb": "Ruby source", ".sql": "SQL", ".csv": "CSV table",
    ".log": "Log file", ".pdf": "PDF document", ".doc": "Word document",
    ".docx": "Word document", ".xls": "Excel sheet", ".xlsx": "Excel sheet",
    ".ppt": "Presentation", ".pptx": "Presentation", ".key": "Keynote", ".pages": "Pages",
    ".zip": "ZIP archive", ".gz": "Gzip archive", ".tar": "Tar archive", ".dmg": "Disk image",
    ".app": "Application", ".svg": "SVG image", ".png": "PNG image", ".jpg": "JPEG image",
    ".jpeg": "JPEG image", ".gif": "GIF image", ".webp": "WebP image", ".heic": "HEIC image",
    ".mp3": "MP3 audio", ".wav": "WAV audio", ".m4a": "M4A audio", ".mp4": "MPEG-4 video",
    ".mov": "QuickTime movie",
}


def kind_of(name: str, is_dir: bool = False) -> str:
    if is_dir:
        return "Application" if name.endswith(".app") else "Folder"
    ext = Path(name).suffix.lower()
    if ext in _KINDS:
        return _KINDS[ext]
    return f"{ext[1:].upper()} file" if ext else "Document"


def _entry(path: Path, st: os.stat_result | None, is_dir: bool) -> dict[str, Any]:
    name = path.name or str(path)
    return {
        "name": name,
        "path": str(path),
        "dir": is_dir,
        "size": 0 if is_dir or st is None else st.st_size,
        "mtime": 0 if st is None else st.st_mtime,
        "mime": "" if is_dir else guess_mime(name),
        "kind": kind_of(name, is_dir),
        "hidden": name.startswith("."),
    }


def _crumbs(path: Path) -> list[dict[str, str]]:
    home = Path.home()
    crumbs = []
    for part in [path, *path.parents]:
        label = part.name or "/"
        if part == home:
            label = "~"
        crumbs.append({"name": label, "path": str(part)})
        if part == home:
            break
    return list(reversed(crumbs))


def list_dir(path: str = "", show_hidden: bool = False) -> dict[str, Any]:
    """A folder's entries for the file dialog, folders first."""
    raw = (path or "").strip() or str(Path.home())
    p = Path(os.path.expandvars(raw)).expanduser()
    if not p.is_absolute():
        p = Path.home() / p
    p = p.resolve()
    if p.is_file():
        p = p.parent
    if not p.is_dir():
        raise FileNotFoundError(f"{p} is not a folder")
    entries: list[dict[str, Any]] = []
    hidden = 0
    truncated = False
    with os.scandir(p) as it:
        for item in it:
            if item.name.startswith("."):
                hidden += 1
                if not show_hidden:
                    continue
            try:
                is_dir = item.is_dir()
                st = item.stat()
            except OSError:
                is_dir, st = False, None
            # .app bundles are folders the user thinks of as files.
            entries.append(_entry(Path(item.path), st, is_dir and not item.name.endswith(".app")))
            if len(entries) >= MAX_LIST:
                truncated = True
                break
    entries.sort(key=lambda e: (not e["dir"], e["name"].lower()))
    parent = str(p.parent) if p.parent != p else ""
    return {"path": str(p), "name": p.name or str(p), "parent": parent,
            "crumbs": _crumbs(p), "entries": entries, "hidden": hidden,
            "truncated": truncated}


def _remembered() -> list[str]:
    try:
        data = json.loads(RECENT_FILE.read_text(encoding="utf-8"))
    except Exception:
        return []
    return [str(x) for x in data if isinstance(x, str)] if isinstance(data, list) else []


def remember(paths: Iterable[str]) -> None:
    """Put picked files at the top of the dialog's Recent list."""
    fresh = [str(Path(p).expanduser()) for p in paths if p]
    merged = list(dict.fromkeys([*fresh, *_remembered()]))[:MAX_RECENT]
    try:
        RECENT_FILE.parent.mkdir(parents=True, exist_ok=True)
        RECENT_FILE.write_text(json.dumps(merged, indent=0), encoding="utf-8")
    except OSError:
        pass


def recent() -> dict[str, Any]:
    """Recently attached files: picked ones plus pasted/dropped copies."""
    seen: dict[str, dict[str, Any]] = {}
    for raw in _remembered():
        p = Path(raw)
        try:
            st = p.stat()
        except OSError:
            continue
        if p.is_file():
            seen[str(p)] = _entry(p, st, False)
    if STAGING_DIR.is_dir():
        staged = []
        for day in STAGING_DIR.iterdir():
            if day.is_dir() and not day.name.startswith("."):
                for f in day.iterdir():
                    if f.is_file():
                        staged.append(f)
        staged.sort(key=lambda f: f.stat().st_mtime, reverse=True)
        for f in staged[:MAX_RECENT]:
            seen.setdefault(str(f), _entry(f, f.stat(), False))
    entries = sorted(seen.values(), key=lambda e: e["mtime"], reverse=True)[:MAX_RECENT]
    return {"path": "", "name": "Recent", "parent": "", "crumbs": [], "entries": entries,
            "hidden": 0, "truncated": False, "virtual": "recent"}


def locations(projects: Iterable[dict[str, str]] = ()) -> dict[str, Any]:
    """Sidebar groups for the file dialog."""
    home = Path.home()
    quick = [{"id": "recent", "name": "Recent", "icon": "clock", "path": ""},
             {"id": "home", "name": home.name or "Home", "icon": "house", "path": str(home)}]
    for name, icon in (("Desktop", "monitor"), ("Documents", "file-text"),
                       ("Downloads", "download"), ("Pictures", "image")):
        p = home / name
        if p.is_dir():
            quick.append({"id": name.lower(), "name": name, "icon": icon, "path": str(p)})
    if STAGING_DIR.is_dir():
        quick.append({"id": "freeda", "name": "Freeda uploads", "icon": "paperclip",
                      "path": str(STAGING_DIR)})

    seen: set[str] = set()
    project_rows = []
    for item in projects:
        path = str(item.get("path") or "")
        if path and path not in seen and Path(path).is_dir():
            seen.add(path)
            project_rows.append({"id": "p:" + path, "name": item.get("name") or Path(path).name,
                                 "icon": "folder-git-2", "path": path})

    places = [{"id": "root", "name": "Computer", "icon": "hard-drive", "path": "/"}]
    volumes = Path("/Volumes")
    if volumes.is_dir():
        try:
            for vol in sorted(volumes.iterdir()):
                if vol.is_dir() and not vol.is_symlink() and not vol.name.startswith("."):
                    places.append({"id": "v:" + vol.name, "name": vol.name, "icon": "hard-drive",
                                   "path": str(vol)})
        except OSError:
            pass
    return {"quick": quick, "projects": project_rows, "places": places, "home": str(home)}


def text_preview(path: str, limit: int = MAX_TEXT_PREVIEW) -> dict[str, Any]:
    """The start of a text file, for the dialog's inspector."""
    p = Path(path).expanduser()
    if not p.is_file():
        raise FileNotFoundError(f"{p} is no longer on disk")
    if not is_text(p, guess_mime(p.name)):
        raise ValueError("Not a text file.")
    with p.open("rb") as fh:
        raw = fh.read(limit + 1)
    text = raw[:limit].decode("utf-8", "replace")
    return {"text": text, "truncated": len(raw) > limit}


def thumbnail(path: str, size: int = 320) -> dict[str, Any]:
    """A small cached JPEG/PNG of an image, so grids stay light over the bridge."""
    p = Path(path).expanduser()
    mime = guess_mime(p.name)
    if not mime.startswith("image/"):
        raise ValueError("Only images have thumbnails.")
    st = p.stat()
    if mime == "image/svg+xml" or st.st_size <= 96 * 1024:
        return preview(str(p))
    import hashlib
    key = hashlib.sha1(f"{p}|{st.st_mtime_ns}|{st.st_size}|{size}".encode()).hexdigest()
    THUMB_DIR.mkdir(parents=True, exist_ok=True)
    cached = THUMB_DIR / f"{key}.jpg"
    if not cached.is_file():
        try:
            from PIL import Image, ImageOps

            with Image.open(p) as im:
                im = ImageOps.exif_transpose(im)
                im.thumbnail((size, size))
                if im.mode not in ("RGB", "L"):
                    bg = Image.new("RGB", im.size, (15, 23, 42))
                    rgba = im.convert("RGBA")
                    bg.paste(rgba, mask=rgba.split()[-1])
                    im = bg
                im.save(cached, "JPEG", quality=82)
        except Exception:
            import shutil
            import subprocess

            if shutil.which("sips"):
                subprocess.run(["sips", "-s", "format", "jpeg", "-Z", str(size), str(p),
                                "--out", str(cached)], capture_output=True, timeout=20, check=False)
            if not cached.is_file():
                return preview(str(p))
    data = base64.b64encode(cached.read_bytes()).decode("ascii")
    return {"mime": "image/jpeg", "url": f"data:image/jpeg;base64,{data}"}
