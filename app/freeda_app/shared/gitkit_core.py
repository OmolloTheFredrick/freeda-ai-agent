"""gitkit core — split out of gitkit.py (see AGENTS.md 700-line rule)."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable, Optional

MAX_OUT = 2_000_000
REF_RE = re.compile(r"^[A-Za-z0-9_][A-Za-z0-9._/@+\-]{0,199}$")
SHA_RE = re.compile(r"^[0-9a-f]{7,40}$")
SLUG_RE = re.compile(r"^[A-Za-z0-9_.\-]+/[A-Za-z0-9_.\-]+$")
LABEL_RE = re.compile(r"^[^\x00-\x1f,]{1,50}$")
BINARY_EXTS = {".png", ".jpg", ".jpeg", ".gif", ".webp", ".ico", ".icns", ".pdf", ".zip", ".gz", ".tar", ".tgz",
               ".7z", ".rar", ".pyc", ".pyo", ".so", ".dylib", ".dll", ".exe", ".bin", ".o", ".a", ".class",
               ".jar", ".woff", ".woff2", ".ttf", ".otf", ".mp3", ".mp4", ".mov", ".wav", ".sqlite", ".db",
               ".sqlite3", ".lock"}
SKIP_DIRS = {".git", ".venv", "venv", "node_modules", "__pycache__", ".idea", ".vscode", "dist", "build",
             ".mypy_cache", ".pytest_cache", ".next", "target"}


class GitError(RuntimeError):
    """A git or gh call failed in a way the person should see."""


def clip(text: str, limit: int) -> tuple[str, bool]:
    if len(text) <= limit:
        return text, False
    return text[:limit] + "\n… (truncated)", True


def _env(extra: Optional[dict] = None) -> dict:
    env = dict(os.environ)
    env.update({"GIT_TERMINAL_PROMPT": "0", "GIT_PAGER": "cat", "PAGER": "cat", "LC_ALL": "C",
                "GCM_INTERACTIVE": "never", "NO_COLOR": "1", "GH_PROMPT_DISABLED": "1", "GH_PAGER": "cat",
                "GH_NO_UPDATE_NOTIFIER": "1", "CLICOLOR": "0"})
    # A desktop process can inherit terminal-only color forcing from its shell.
    # gh then writes ANSI escapes into captured JSON despite NO_COLOR.
    for key in ("GH_FORCE_TTY", "CLICOLOR_FORCE", "FORCE_COLOR"):
        env.pop(key, None)
    env.setdefault("GIT_SSH_COMMAND", "ssh -o BatchMode=yes")
    if extra:
        env.update(extra)
    return env


def valid_ref(name: str) -> str:
    name = str(name or "").strip()
    if not REF_RE.match(name) or ".." in name or "@{" in name or name.endswith((".lock", "/", ".")):
        raise GitError(f"Not a valid branch name: {name!r}")
    return name


def valid_sha(sha: str) -> str:
    sha = str(sha or "").strip().lower()
    if not SHA_RE.match(sha):
        raise GitError("Not a valid commit id")
    return sha


# ---------------------------------------------------------------------------------- git
class Repo:
    """Read-mostly wrapper around one working tree."""

    def __init__(self, root: str) -> None:
        self.root = os.path.realpath(root)

    # -- plumbing ------------------------------------------------------------------
    def run(self, *args: str, input_text: Optional[str] = None, timeout: int = 15, check: bool = True,
            readonly: bool = True, cwd: Optional[str] = None) -> tuple[int, str, str]:
        cmd = ["git", "--no-pager"]
        if readonly:
            cmd.append("--no-optional-locks")
        cmd += ["-c", "core.quotepath=off", "-c", "color.ui=never"] + [str(a) for a in args]
        try:
            p = subprocess.run(cmd, cwd=cwd or self.root, input=input_text, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout, env=_env())
        except subprocess.TimeoutExpired:
            raise GitError(f"git {args[0]} timed out after {timeout}s") from None
        except FileNotFoundError:
            raise GitError("git is not installed") from None
        out = p.stdout if len(p.stdout) <= MAX_OUT else p.stdout[:MAX_OUT]
        if check and p.returncode != 0:
            raise GitError((p.stderr or p.stdout).strip()[:600] or f"git {args[0]} failed ({p.returncode})")
        return p.returncode, out, p.stderr

    def safe_rel(self, rel: str) -> str:
        rel = str(rel or "").replace("\\", "/")
        if not rel or "\x00" in rel or os.path.isabs(rel) or any(part == ".." for part in rel.split("/")):
            raise GitError("Path is outside the project")
        full = os.path.realpath(os.path.join(self.root, rel))
        if full != self.root and not full.startswith(self.root + os.sep):
            raise GitError("Path is outside the project")
        return rel

    def is_repo(self) -> bool:
        try:
            rc, out, _ = self.run("rev-parse", "--is-inside-work-tree", check=False)
        except GitError:
            return False
        return rc == 0 and out.strip() == "true"

    def has_commits(self) -> bool:
        return self.run("rev-parse", "--verify", "-q", "HEAD", check=False)[0] == 0

    def remotes(self) -> list[str]:
        rc, out, _ = self.run("remote", check=False)
        return [x for x in out.split() if x] if rc == 0 else []

    def default_branch(self) -> str:
        rc, out, _ = self.run("symbolic-ref", "-q", "--short", "refs/remotes/origin/HEAD", check=False)
        if rc == 0 and out.strip():
            return out.strip()
        for cand in ("origin/main", "origin/master", "main", "master"):
            if self.run("show-ref", "--verify", "--quiet", f"refs/remotes/{cand}" if cand.startswith("origin/")
                        else f"refs/heads/{cand}", check=False)[0] == 0:
                return cand
        return ""

    # -- files ---------------------------------------------------------------------
    def files(self, cap: int = 5000) -> dict:
        """Project files for the tree: git's own list (respects .gitignore) or a plain walk."""
        out: list[str] = []
        in_git = self.is_repo()
        if in_git:
            rc, raw, _ = self.run("ls-files", "-z", "--cached", "--others", "--exclude-standard", check=False)
            for rel in (raw.split("\0") if rc == 0 else []):
                if not rel or rel.endswith("/"):
                    continue
                parts = rel.split("/")
                if any(p in SKIP_DIRS for p in parts[:-1]) or os.path.splitext(rel)[1].lower() in BINARY_EXTS:
                    continue
                if os.path.lexists(os.path.join(self.root, rel)):
                    out.append(rel)
                if len(out) >= cap:
                    break
        else:
            for dp, dn, fn in os.walk(self.root):
                dn[:] = sorted(d for d in dn if d not in SKIP_DIRS and not d.startswith("."))
                if dp[len(self.root):].count(os.sep) > 7:
                    dn[:] = []
                for f in sorted(fn):
                    if os.path.splitext(f)[1].lower() not in BINARY_EXTS and not f.startswith(".DS_"):
                        out.append(os.path.relpath(os.path.join(dp, f), self.root))
                if len(out) >= cap:
                    break
        return {"files": sorted(set(out), key=lambda p: (p.count("/") > 0, p.lower())), "git": in_git,
                "truncated": len(out) >= cap}

    # -- state ---------------------------------------------------------------------
    def status(self) -> dict:
        if not self.is_repo():
            return {"ok": True, "repo": False}
        rc, raw, _ = self.run("status", "--porcelain=v2", "--branch", "-z", check=False)
        if rc != 0:
            return {"ok": True, "repo": False}
        st: dict[str, Any] = {"ok": True, "repo": True, "branch": "", "oid": "", "upstream": "", "ahead": 0,
                              "behind": 0, "detached": False, "files": []}
        parts = raw.split("\0")
        i = 0
        while i < len(parts):
            line = parts[i]
            i += 1
            if not line:
                continue
            if line.startswith("# branch.head "):
                st["branch"] = line[14:]
                st["detached"] = st["branch"] == "(detached)"
            elif line.startswith("# branch.oid "):
                st["oid"] = line[13:]
            elif line.startswith("# branch.upstream "):
                st["upstream"] = line[18:]
            elif line.startswith("# branch.ab "):
                m = re.match(r"# branch\.ab \+(\d+) -(\d+)", line)
                if m:
                    st["ahead"], st["behind"] = int(m.group(1)), int(m.group(2))
            elif line[0] == "1":
                f = line.split(" ", 8)
                if len(f) == 9:
                    st["files"].append({"path": f[8], "x": f[1][0], "y": f[1][1]})
            elif line[0] == "2":
                f = line.split(" ", 9)
                orig = parts[i] if i < len(parts) else ""
                i += 1
                if len(f) == 10:
                    st["files"].append({"path": f[9], "x": f[1][0], "y": f[1][1], "orig": orig})
            elif line[0] == "u":
                f = line.split(" ", 10)
                if len(f) == 11:
                    st["files"].append({"path": f[10], "x": "U", "y": "U", "conflict": True})
            elif line[0] == "?":
                st["files"].append({"path": line[2:], "x": "?", "y": "?", "untracked": True})
        st["clean"] = not st["files"]
        st["staged"] = sum(1 for f in st["files"] if f["x"] not in ".?")
        st["changed"] = len(st["files"])
        return st

    def log(self, limit: int = 200, branch: str = "") -> dict:
        limit = max(1, min(int(limit or 200), 600))
        fmt = "--format=%H%x1f%P%x1f%an%x1f%at%x1f%D%x1f%s%x1e"
        revs = [valid_ref(branch)] if branch else ["--branches", "--remotes", "--tags", "HEAD"]
        rc, raw, _ = self.run("log", "--topo-order", "-n", str(limit), fmt, *revs, check=False)
        if rc != 0:
            return {"ok": True, "commits": []}
        remotes = set(self.remotes())
        commits = []
        for rec in raw.split("\x1e"):
            rec = rec.strip("\n")
            if not rec:
                continue
            f = rec.split("\x1f")
            if len(f) < 6:
                continue
            refs = []
            for item in [x.strip() for x in f[4].split(",") if x.strip()]:
                if item.startswith("HEAD -> "):
                    refs.append({"name": item[8:], "kind": "branch", "head": True})
                elif item == "HEAD":
                    refs.append({"name": "HEAD", "kind": "head", "head": True})
                elif item.startswith("tag: "):
                    refs.append({"name": item[5:], "kind": "tag"})
                else:
                    kind = "remote" if item.split("/")[0] in remotes else "branch"
                    refs.append({"name": item, "kind": kind})
            commits.append({"sha": f[0], "short": f[0][:7], "parents": f[1].split() if f[1] else [],
                            "author": f[2], "ts": int(f[3] or 0), "refs": refs, "subject": f[5]})
        return {"ok": True, "commits": commits}

    def branches(self) -> dict:
        fmt = "%(refname)%1f%(refname:short)%1f%(objectname:short)%1f%(upstream:short)%1f%(upstream:track)%1f%(HEAD)%1f%(committerdate:unix)%1f%(subject)"
        rc, raw, _ = self.run("for-each-ref", f"--format={fmt}", "refs/heads", "refs/remotes", check=False)
        local, remote, current = [], [], ""
        for line in (raw.splitlines() if rc == 0 else []):
            f = line.split("\x1f")
            if len(f) < 8 or f[0].endswith("/HEAD"):
                continue
            track = f[4]
            a = re.search(r"ahead (\d+)", track)
            b = re.search(r"behind (\d+)", track)
            item = {"name": f[1], "sha": f[2], "upstream": f[3], "ahead": int(a.group(1)) if a else 0,
                    "behind": int(b.group(1)) if b else 0, "gone": "gone" in track, "current": f[5] == "*",
                    "ts": int(f[6] or 0), "subject": f[7]}
            if f[0].startswith("refs/heads/"):
                local.append(item)
                if item["current"]:
                    current = item["name"]
            else:
                remote.append(item)
        local.sort(key=lambda x: (not x["current"], -x["ts"]))
        remote.sort(key=lambda x: -x["ts"])
        return {"ok": True, "current": current, "local": local, "remote": remote}

    def worktrees(self) -> dict:
        rc, raw, _ = self.run("worktree", "list", "--porcelain", check=False)
        items: list[dict] = []
        cur: dict = {}
        for line in (raw.splitlines() + [""] if rc == 0 else []):
            if not line.strip():
                if cur:
                    items.append(cur)
                    cur = {}
                continue
            key, _, val = line.partition(" ")
            if key == "worktree":
                cur = {"path": val, "head": "", "branch": "", "detached": False, "bare": False, "locked": False,
                       "prunable": False, "reason": ""}
            elif key == "HEAD":
                cur["head"] = val[:7]
            elif key == "branch":
                cur["branch"] = val[11:] if val.startswith("refs/heads/") else val
            elif key == "detached":
                cur["detached"] = True
            elif key == "bare":
                cur["bare"] = True
            elif key == "locked":
                cur["locked"], cur["reason"] = True, val
            elif key == "prunable":
                cur["prunable"], cur["reason"] = True, val
        for n, w in enumerate(items):
            w["main"] = n == 0
            real = os.path.realpath(w["path"])
            w["current"] = real == self.root
            w["freeda"] = f"{os.sep}freeda-code{os.sep}" in real + os.sep or w["branch"].startswith("freeda-code/")
            w["dirty"] = None
            if n < 16 and not w["bare"] and not w["prunable"] and os.path.isdir(real):
                try:
                    rc2, out2, _ = self.run("status", "--porcelain", "--untracked-files=no", timeout=5, check=False,
                                            cwd=real)
                    w["dirty"] = bool(out2.strip()) if rc2 == 0 else None
                except GitError:
                    pass
        return {"ok": True, "worktrees": items}

    def show(self, sha: str) -> dict:
        sha = valid_sha(sha)
        rc, raw, _ = self.run("log", "-1", "--format=%H%x1f%P%x1f%an%x1f%ae%x1f%at%x1f%D%x1f%B", sha)
        f = raw.split("\x1f", 6)
        if len(f) < 7:
            raise GitError("Could not read that commit")
        files: dict[str, dict] = {}
        _, ns, _ = self.run("show", "--numstat", "--format=", "-M", sha, check=False)
        for line in ns.splitlines():
            p = line.split("\t")
            if len(p) >= 3:
                path = p[2].split(" => ")[-1].strip("{} ") if " => " in p[2] else p[2]
                files[path] = {"path": path, "add": None if p[0] == "-" else int(p[0]),
                               "del": None if p[1] == "-" else int(p[1]), "status": "M"}
        _, st, _ = self.run("diff-tree", "--no-commit-id", "--name-status", "-r", "-M", "--root", sha, check=False)
        for line in st.splitlines():
            p = line.split("\t")
            if len(p) >= 2:
                path = p[-1]
                files.setdefault(path, {"path": path, "add": None, "del": None})["status"] = p[0][0]
        return {"ok": True, "sha": f[0], "short": f[0][:7], "parents": f[1].split(), "author": f[2], "email": f[3],
                "ts": int(f[4] or 0), "refs": f[5], "message": f[6].strip(), "files": list(files.values())}

    def diff(self, path: str = "", staged: bool = False, sha: str = "", limit: int = 60000) -> dict:
        args = ["--no-color", "--no-ext-diff", "--unified=3"]
        if sha:
            rc, out, _ = self.run("show", "--format=", "--patch", *args, valid_sha(sha), *(["--", self.safe_rel(path)] if path else []),
                                  timeout=20, check=False)
        elif path and not staged and self._untracked(path):
            rc, out, _ = self.run("diff", "--no-index", *args, "--", os.devnull, self.safe_rel(path), check=False)
        else:
            rc, out, _ = self.run("diff", *args, *(["--cached"] if staged else []),
                                  *(["--", self.safe_rel(path)] if path else []), timeout=20, check=False)
        text, trunc = clip(out, limit)
        return {"ok": True, "text": text, "truncated": trunc}

    def _untracked(self, path: str) -> bool:
        rel = self.safe_rel(path)
        return self.run("ls-files", "--error-unmatch", "--", rel, check=False)[0] != 0

    # -- actions (non-destructive) -------------------------------------------------
    def stage(self, paths: Optional[list[str]] = None) -> dict:
        if paths:
            self.run("add", "--", *[self.safe_rel(p) for p in paths], readonly=False)
        else:
            self.run("add", "-A", readonly=False)
        return {"ok": True}

    def unstage(self, paths: Optional[list[str]] = None) -> dict:
        # Path-limited mixed reset: only changes the index, never the working tree.
        if not self.has_commits():
            # No HEAD to reset to: drop the paths from the index instead (working tree untouched).
            args = ["rm", "-r", "--cached", "-q", "--ignore-unmatch", "--"]
            args += [self.safe_rel(p) for p in paths] if paths else ["."]
            self.run(*args, readonly=False, check=False)
        elif paths:
            self.run("reset", "-q", "--", *[self.safe_rel(p) for p in paths], readonly=False, check=False)
        else:
            self.run("reset", "-q", readonly=False, check=False)
        return {"ok": True}

    def commit(self, message: str) -> dict:
        message = str(message or "").strip()
        if not message:
            raise GitError("Write a commit message first")
        if len(message) > 10000:
            raise GitError("Commit message is too long")
        if self.run("diff", "--cached", "--quiet", check=False)[0] == 0:
            raise GitError("Nothing is staged")
        _, out, _ = self.run("commit", "-F", "-", input_text=message + "\n", timeout=120, readonly=False)
        sha = self.run("rev-parse", "--short", "HEAD", check=False)[1].strip()
        return {"ok": True, "sha": sha, "summary": (out.strip().splitlines() or [""])[0]}

    def switch(self, name: str, create: bool = False) -> dict:
        name = valid_ref(name)
        if create:
            self.run("check-ref-format", "--branch", name)
            self.run("switch", "-c", name, readonly=False)
        elif self.run("show-ref", "--verify", "--quiet", f"refs/heads/{name}", check=False)[0] == 0:
            self.run("switch", name, readonly=False)
        elif self.run("show-ref", "--verify", "--quiet", f"refs/remotes/{name}", check=False)[0] == 0:
            self.run("switch", "--track", name, readonly=False)
        else:
            raise GitError(f"No branch named {name}")
        return {"ok": True, "branch": name}

    def fetch(self) -> dict:
        self.run("fetch", "--all", "--prune", "--quiet", timeout=90, readonly=False)
        return {"ok": True}

    # -- context for AI ------------------------------------------------------------
    def changes_context(self, limit: int = 14000) -> tuple[str, str, bool]:
        st = self.status()
        if not st.get("repo") or st.get("clean"):
            raise GitError("There are no changes")
        staged = st.get("staged", 0) > 0
        head = [f"{f['x']}{f['y']} {f['path']}" for f in st["files"][:60]]
        _, stat, _ = self.run("diff", *(["--cached"] if staged else []), "--stat", "--no-color", check=False)
        _, patch, _ = self.run("diff", *(["--cached"] if staged else []), "--no-color", "--unified=2", check=False,
                               timeout=20)
        body, trunc = clip(patch, limit)
        untracked = [f["path"] for f in st["files"] if f.get("untracked")][:20]
        text = "Status:\n" + "\n".join(head) + "\n\nStat:\n" + stat.strip() + "\n\nDiff:\n" + body
        if untracked and not staged:
            text += "\n\nNew untracked files: " + ", ".join(untracked)
        return text, "staged" if staged else "working tree", trunc

    def commit_context(self, sha: str, limit: int = 14000) -> tuple[str, bool]:
        sha = valid_sha(sha)
        _, out, _ = self.run("show", "--stat", "--patch", "--no-color", "--unified=2", sha, timeout=20, check=False)
        return clip(out, limit)

    def branch_context(self, base: str = "", limit: int = 14000) -> tuple[str, str, bool]:
        base = valid_ref(base) if base else self.default_branch()
        if not base:
            raise GitError("No base branch to compare with")
        _, log, _ = self.run("log", f"{base}..HEAD", "--format=%h %s", "-n", "40", check=False)
        if not log.strip():
            raise GitError(f"This branch has no commits beyond {base}")
        _, stat, _ = self.run("diff", "--stat", "--no-color", f"{base}...HEAD", check=False)
        _, patch, _ = self.run("diff", "--no-color", "--unified=2", f"{base}...HEAD", check=False, timeout=20)
        body, trunc = clip(patch, limit)
        return f"Base: {base}\n\nCommits:\n{log.strip()}\n\nStat:\n{stat.strip()}\n\nDiff:\n{body}", base, trunc


