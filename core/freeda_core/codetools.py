"""Phase C2 (§22): the project-root jail and the direct code tools.

Native code mode (``FREEDA_CODE_NATIVE=1``) runs on PyClaw, so Freeda's own
model can read the project directly instead of only through the OpenCode
backend. Everything is confined to one project root by :class:`ProjectRoot`:

  * every path is resolved with ``realpath`` and must stay inside the root, so
    ``..`` and a symlink that points outside cannot escape it;
  * writes under ``.git/`` are refused, and so are ``.env``-like secret files;
  * every read, search and diff is capped at a byte budget.

The read-only tools are ``code_read``, ``code_search``, ``code_diff`` and
``git_status``; ``code_patch`` applies a unified diff and is gated by the
approval broker. There is deliberately **no shell tool**: paths are handed to
subprocesses as list arguments, never through a shell, so a folder name with a
space (or any other metacharacter) cannot change what runs.

Standard library only (plus PyClaw's ``BaseTool``/``ToolResult``).
"""
from __future__ import annotations

import asyncio
import fnmatch
import os
import re
import subprocess
from pathlib import Path
from typing import Any, Optional

from pyclaw.agents.tools.file_tools import BaseTool
from pyclaw.agents.types import ToolResult

#: Names the tools this module contributes; ``context.combined_tools`` uses it
#: to build the native code toolset.
CODE_TOOL_NAMES: tuple[str, ...] = (
    "code_read", "code_search", "code_diff", "git_status", "code_patch",
)

#: Read/search/diff output caps (bytes of text returned to the model).
MAX_READ_BYTES = 200_000
MAX_OUTPUT_CHARS = 40_000
#: Largest file code_search will scan; anything bigger is skipped, not read.
MAX_SCAN_BYTES = 1_000_000
#: Largest unified diff code_patch will accept.
MAX_PATCH_BYTES = 400_000

#: ``.env``-like and key material. Never read, never written.
_SECRET_GLOBS = (
    ".env", ".env.*", "*.env", "*.pem", "*.key", "*.p12", "*.pfx",
    "id_rsa", "id_ed25519", "id_ecdsa", ".netrc", ".npmrc", ".pgpass",
    "credentials", "credentials.json", "secrets.*",
)
#: The usual safe templates, which are meant to be committed and read.
_SECRET_OK = {".env.example", ".env.sample", ".env.template", ".env.dist"}


class JailError(ValueError):
    """A path, or a request, fell outside the project root's rules."""


def project_root() -> Optional[str]:
    """The selected code project folder, else the process cwd.

    Read lazily so importing this module never pulls in ``code_backend``.
    """
    try:
        from freeda_app.runtime import code_backend

        folder = code_backend.folder()
        if folder:
            return folder
    except Exception:  # noqa: BLE001 - a missing backend falls back to cwd
        pass
    return os.getcwd()


def _is_secret_name(name: str) -> bool:
    low = str(name).lower()
    if low in _SECRET_OK:
        return False
    return any(fnmatch.fnmatch(low, pat) for pat in _SECRET_GLOBS)


class ProjectRoot:
    """A project root that every direct code tool is confined to."""

    def __init__(self, root: str) -> None:
        resolved = os.path.realpath(os.path.expanduser(str(root or "")))
        if not resolved or not os.path.isdir(resolved):
            raise JailError(f"not a folder: {root!r}")
        self.root = Path(resolved)

    # -- resolution --------------------------------------------------------
    def resolve(self, rel: str, *, write: bool = False,
                allow_secret: bool = False) -> Path:
        """Resolve ``rel`` inside the root, or raise :class:`JailError`.

        ``rel`` may be absolute or relative; the result is always realpath'd,
        so an escaping symlink is caught here rather than at open time.
        """
        raw = str(rel or "").strip()
        if not raw:
            raise JailError("a path is required")
        candidate = Path(raw)
        if candidate.is_absolute():
            target = Path(os.path.realpath(os.path.expanduser(raw)))
        else:
            target = Path(os.path.realpath(os.path.join(self.root, raw)))
        try:
            parts = target.relative_to(self.root).parts
        except ValueError:
            raise JailError(f"{rel!r} escapes the project root") from None
        if ".git" in parts:
            raise JailError("`.git` is off limits")
        if not allow_secret and _is_secret_name(target.name):
            raise JailError(f"{target.name!r} looks like a secret file")
        if write and target == self.root:
            raise JailError("refusing to write to the project root itself")
        return target

    def relative(self, path: Path) -> str:
        try:
            return str(Path(path).relative_to(self.root))
        except ValueError:
            return str(path)

    # -- git ---------------------------------------------------------------
    def git(self, args: list[str], *, timeout: float = 20.0) -> tuple[int, str]:
        """Run ``git -C root <args>``; returns ``(returncode, output)``."""
        try:
            result = subprocess.run(
                ["git", "-C", str(self.root), *args],
                capture_output=True, text=True, timeout=timeout, check=False)
        except (OSError, subprocess.TimeoutExpired) as exc:
            return 1, f"git failed: {type(exc).__name__}: {exc}"
        out = (result.stdout or "") + (result.stderr or "")
        return result.returncode, out


# --------------------------------------------------------------------------- helpers

def _clip(text: str, limit: int = MAX_OUTPUT_CHARS) -> str:
    if len(text) <= limit:
        return text
    return text[:limit] + f"\n... [truncated, {len(text) - limit} more chars]"


def _jail_for(args: dict[str, Any]) -> ProjectRoot:
    root = str(args.get("root") or "").strip() or project_root()
    if not root:
        raise JailError("no project folder is selected")
    return ProjectRoot(root)


def _read_lines(path: Path, *, max_bytes: int = MAX_READ_BYTES) -> tuple[str, bool]:
    with path.open("rb") as handle:
        raw = handle.read(max_bytes + 1)
    truncated = len(raw) > max_bytes
    text = raw[:max_bytes].decode("utf-8", "replace")
    return text, truncated


# --------------------------------------------------------------------------- read

class CodeReadTool(BaseTool):
    name = "code_read"
    description = (
        "Read a text file inside the selected project folder. Returns numbered "
        "lines so a later code_patch can be written against them. Arguments: "
        "path (required, inside the project), optional start/end (1-based lines)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "start": {"type": "integer"},
            "end": {"type": "integer"},
            "root": {"type": "string"},
        },
        "required": ["path"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        try:
            jail = _jail_for(args)
            target = jail.resolve(str(args.get("path") or ""))
        except JailError as exc:
            return ToolResult.text(f"Error: {exc}", is_error=True)
        if not target.is_file():
            return ToolResult.text(f"Error: not a file: {args.get('path')!r}",
                                   is_error=True)
        try:
            text, truncated = _read_lines(target)
        except OSError as exc:
            return ToolResult.text(f"Error: {exc}", is_error=True)
        lines = text.splitlines()
        start = max(1, int(args.get("start") or 1))
        end = int(args.get("end") or 0) or len(lines)
        end = max(start, min(end, len(lines)))
        body = "\n".join(f"{i:>5}  {lines[i - 1]}" for i in range(start, end + 1))
        header = f"{jail.relative(target)} (lines {start}-{end} of {len(lines)})"
        if truncated:
            header += " [file was truncated at the read cap]"
        return ToolResult.text(f"{header}\n{body}" if body else header)


# --------------------------------------------------------------------------- search

class CodeSearchTool(BaseTool):
    name = "code_search"
    description = (
        "Search file contents inside the selected project folder with a regular "
        "expression (falls back to a literal substring when the regex is "
        "invalid). Returns path:line: text matches. Arguments: pattern "
        "(required), optional path (subfolder), glob (e.g. '*.py'), "
        "max_results."
    )
    parameters = {
        "type": "object",
        "properties": {
            "pattern": {"type": "string"},
            "path": {"type": "string"},
            "glob": {"type": "string"},
            "max_results": {"type": "integer"},
            "root": {"type": "string"},
        },
        "required": ["pattern"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        pattern = str(args.get("pattern") or "")
        if not pattern:
            return ToolResult.text("Error: pattern is required.", is_error=True)
        try:
            jail = _jail_for(args)
            base = jail.resolve(str(args.get("path") or "."))
        except JailError as exc:
            return ToolResult.text(f"Error: {exc}", is_error=True)
        if not base.exists():
            return ToolResult.text(f"Error: not found: {args.get('path')!r}",
                                   is_error=True)
        try:
            rx = re.compile(pattern)
        except re.error:
            rx = None
        glob = str(args.get("glob") or "").strip()
        limit = max(1, min(int(args.get("max_results") or 60), 500))
        hits: list[str] = []
        for file_path in _walk_files(base):
            if glob and not fnmatch.fnmatch(file_path.name, glob):
                continue
            if _is_secret_name(file_path.name):
                continue
            try:
                if file_path.stat().st_size > MAX_SCAN_BYTES:
                    continue
                text = file_path.read_text(encoding="utf-8", errors="replace")
            except OSError:
                continue
            for number, line in enumerate(text.splitlines(), 1):
                matched = bool(rx.search(line)) if rx else (pattern in line)
                if matched:
                    hits.append(f"{jail.relative(file_path)}:{number}: {line.strip()[:400]}")
                    if len(hits) >= limit:
                        break
            if len(hits) >= limit:
                break
        if not hits:
            return ToolResult.text(f"no matches for {pattern!r}")
        return ToolResult.text(_clip("\n".join(hits)))


def _walk_files(base: Path):
    """Yield files under ``base`` (a file yields itself), skipping ``.git``."""
    if base.is_file():
        yield base
        return
    for dirpath, dirnames, filenames in os.walk(base):
        dirnames[:] = [d for d in dirnames
                       if d not in {".git", "node_modules", "__pycache__", ".venv"}]
        for name in filenames:
            yield Path(dirpath) / name


# --------------------------------------------------------------------------- diff / status

class CodeDiffTool(BaseTool):
    name = "code_diff"
    description = (
        "Show the uncommitted git diff for the selected project folder "
        "(read-only). Arguments: optional path (limit to one file), optional "
        "staged (true to show the staged diff)."
    )
    parameters = {
        "type": "object",
        "properties": {
            "path": {"type": "string"},
            "staged": {"type": "boolean"},
            "root": {"type": "string"},
        },
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        try:
            jail = _jail_for(args)
        except JailError as exc:
            return ToolResult.text(f"Error: {exc}", is_error=True)
        git_args = ["diff", "--no-color", "--no-ext-diff"]
        if args.get("staged"):
            git_args.append("--staged")
        path = str(args.get("path") or "").strip()
        if path:
            try:
                target = jail.resolve(path)
            except JailError as exc:
                return ToolResult.text(f"Error: {exc}", is_error=True)
            git_args += ["--", jail.relative(target)]
        code, out = jail.git(git_args)
        if code != 0 and not out.strip():
            return ToolResult.text(f"git diff failed (exit {code})", is_error=True)
        return ToolResult.text(_clip(out.strip() or "no changes"))


class GitStatusTool(BaseTool):
    name = "git_status"
    description = (
        "Show `git status --short --branch` for the selected project folder "
        "(read-only). Arguments: none. Useful before and after a code task."
    )
    parameters = {"type": "object", "properties": {"root": {"type": "string"}}}

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        try:
            jail = _jail_for(args)
        except JailError as exc:
            return ToolResult.text(f"Error: {exc}", is_error=True)
        code, out = jail.git(["status", "--short", "--branch"])
        if code != 0 and not out.strip():
            return ToolResult.text(f"git status failed (exit {code})", is_error=True)
        return ToolResult.text(_clip(out.strip() or "clean"))


# --------------------------------------------------------------------------- patch

class CodePatchTool(BaseTool):
    name = "code_patch"
    description = (
        "Apply a unified diff inside the selected project folder. Requires the "
        "owner's approval. Arguments: patch (required, a unified diff), "
        "optional summary. Paths in the diff must stay inside the project and "
        "must not touch .git or secret files."
    )
    parameters = {
        "type": "object",
        "properties": {
            "patch": {"type": "string"},
            "summary": {"type": "string"},
            "root": {"type": "string"},
        },
        "required": ["patch"],
    }

    async def execute(self, call_id: str, args: dict) -> ToolResult:
        patch = str(args.get("patch") or "")
        if not patch.strip():
            return ToolResult.text("Error: patch is required.", is_error=True)
        if len(patch.encode("utf-8")) > MAX_PATCH_BYTES:
            return ToolResult.text("Error: patch is too large.", is_error=True)
        try:
            jail = _jail_for(args)
            targets = _patch_targets(patch)
        except JailError as exc:
            return ToolResult.text(f"Error: {exc}", is_error=True)
        if not targets:
            return ToolResult.text("Error: the diff names no file targets.",
                                   is_error=True)
        for rel in targets:
            try:
                jail.resolve(rel, write=True)
            except JailError as exc:
                return ToolResult.text(f"Error: refusing to patch {rel}: {exc}",
                                       is_error=True)
        approved, reason = await _ask_patch(args, targets)
        if not approved:
            return ToolResult.text(f"code_patch was not approved: {reason}")
        code, out = _apply_patch(jail, patch)
        if code != 0:
            return ToolResult.text(f"Error: patch did not apply:\n{_clip(out)}",
                                   is_error=True)
        return ToolResult.text(
            f"applied patch to {len(targets)} file(s): {', '.join(targets)}"
            + (f"\n{_clip(out.strip())}" if out.strip() else ""))


_DIFF_TARGET_RE = re.compile(r"^\+\+\+ (?:b/)?(.+?)(?:\t.*)?$", re.MULTILINE)


def _patch_targets(patch: str) -> list[str]:
    """The paths a unified diff writes, from its ``+++`` headers."""
    targets: list[str] = []
    for raw in _DIFF_TARGET_RE.findall(patch):
        name = raw.strip()
        if name in {"", "/dev/null"}:
            continue
        if name not in targets:
            targets.append(name)
    return targets


def _apply_patch(jail: ProjectRoot, patch: str) -> tuple[int, str]:
    """Apply ``patch`` at the root with ``git apply`` (never through a shell)."""
    try:
        result = subprocess.run(
            ["git", "-C", str(jail.root), "apply", "--whitespace=nowarn", "-"],
            input=patch, capture_output=True, text=True, timeout=30, check=False)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return 1, f"git apply failed: {type(exc).__name__}: {exc}"
    return result.returncode, (result.stdout or "") + (result.stderr or "")


async def _ask_patch(args: dict[str, Any], targets: list[str]) -> tuple[bool, str]:
    """Ask the owner through the broker; no UI or no answer means deny."""
    from freeda_app.runtime import approvals

    summary = str(args.get("summary") or "").strip()
    request = approvals.ApprovalRequest(
        title="Freeda wants to patch files",
        message=summary or f"Apply a patch to {len(targets)} file(s).",
        code="\n".join(targets),
        kind="approval",
        question="Apply this patch?",
        meta=[{"label": "chain", "value": "code_patch"},
              {"label": "files", "value": str(len(targets))}],
    )
    loop = asyncio.get_running_loop()
    decision = await loop.run_in_executor(
        None, lambda: approvals.BROKER.request(request, timeout=300.0))
    return bool(decision.approved), decision.reason or decision.source


#: Convenience for callers that want every class in one list.
ALL_TOOLS: tuple[type[BaseTool], ...] = (
    CodeReadTool, CodeSearchTool, CodeDiffTool, GitStatusTool, CodePatchTool,
)
