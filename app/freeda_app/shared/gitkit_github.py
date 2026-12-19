"""gitkit github — split out of gitkit.py (see AGENTS.md 700-line rule)."""
from __future__ import annotations

import json
import re
import shutil
import subprocess
from typing import Any, Optional

from freeda_app.shared.gitkit_core import (
    LABEL_RE, MAX_OUT, SLUG_RE, GitError, Repo, _env, clip, valid_ref,
)

# ---------------------------------------------------------------------------------- GitHub (gh CLI)
def _slug_from_url(url: str) -> str:
    m = re.search(r"github\.com[:/]([^/\s]+)/([^/\s]+?)(?:\.git)?/?$", url.strip())
    return f"{m.group(1)}/{m.group(2)}" if m else ""


def rollup(items: Any) -> dict:
    """Collapse a statusCheckRollup list into counts."""
    out = {"pass": 0, "fail": 0, "pending": 0, "total": 0}
    for it in items or []:
        out["total"] += 1
        state = str(it.get("conclusion") or it.get("state") or it.get("status") or "").upper()
        if state in ("SUCCESS", "NEUTRAL", "SKIPPED"):
            out["pass"] += 1
        elif state in ("FAILURE", "ERROR", "TIMED_OUT", "CANCELLED", "ACTION_REQUIRED", "STARTUP_FAILURE"):
            out["fail"] += 1
        else:
            out["pending"] += 1
    return out


class GitHub:
    """gh CLI wrapper. Reads freely; writes (comment, create) only when a person clicked."""

    def __init__(self) -> None:
        self.bin = shutil.which("gh") or ""

    def available(self) -> bool:
        return bool(self.bin)

    def _gh(self, *args: str, input_text: Optional[str] = None, timeout: int = 30) -> str:
        if not self.bin:
            raise GitError("GitHub CLI (gh) is not installed")
        try:
            p = subprocess.run([self.bin, *[str(a) for a in args]], input=input_text, capture_output=True, text=True,
                               encoding="utf-8", errors="replace", timeout=timeout, env=_env())
        except subprocess.TimeoutExpired:
            raise GitError(f"gh {args[0]} timed out after {timeout}s") from None
        if p.returncode != 0:
            raise GitError((p.stderr or p.stdout).strip()[:500] or f"gh {args[0]} failed")
        return p.stdout[:MAX_OUT]

    def _json(self, *args: str, timeout: int = 30) -> Any:
        out = self._gh(*args, timeout=timeout)
        # `gh` can prefix a UTF-8 BOM or inherit forced ANSI colors from the
        # launching shell. Strip both before parsing captured API JSON.
        text = re.sub(r"\x1b\[[0-?]*[ -/]*[@-~]", "", out or "").lstrip("\ufeff").strip()
        if not text:
            return None
        try:
            return json.loads(text)
        except ValueError as exc:
            raise GitError(f"gh returned something unreadable ({exc}); first bytes: {text[:120]!r}") from None

    @staticmethod
    def slug_for(root: str) -> str:
        try:
            rc, out, _ = Repo(root).run("remote", "get-url", "origin", check=False)
        except GitError:
            return ""
        return _slug_from_url(out) if rc == 0 else ""

    @staticmethod
    def check_slug(slug: str) -> str:
        if not SLUG_RE.match(str(slug or "")):
            raise GitError("Not a GitHub repository")
        return slug

    def auth(self) -> dict:
        if not self.bin:
            return {"available": False, "authed": False, "user": ""}
        p = subprocess.run([self.bin, "auth", "status"], capture_output=True, text=True, timeout=15, env=_env())
        user = ""
        if p.returncode == 0:
            try:
                user = self._gh("api", "user", "--jq", ".login", timeout=15).strip()
            except GitError:
                pass
        return {"available": True, "authed": p.returncode == 0, "user": user}

    def repo(self, slug: str) -> dict:
        d = self._json("api", f"repos/{self.check_slug(slug)}")
        return {"slug": d.get("full_name", slug), "description": d.get("description") or "", "url": d.get("html_url", ""),
                "private": bool(d.get("private")), "stars": d.get("stargazers_count", 0), "forks": d.get("forks_count", 0),
                "open_issues": d.get("open_issues_count", 0), "default_branch": d.get("default_branch", ""),
                "language": d.get("language") or "", "pushed": d.get("pushed_at", ""), "archived": bool(d.get("archived"))}

    def repos(self, limit: int = 40) -> list[dict]:
        rows = self._json("repo", "list", "--limit", str(max(1, min(limit, 100))), "--json",
                          "nameWithOwner,description,isPrivate,pushedAt,primaryLanguage,url", timeout=40) or []
        return [{"slug": r.get("nameWithOwner", ""), "description": r.get("description") or "",
                 "private": bool(r.get("isPrivate")), "pushed": r.get("pushedAt", ""),
                 "language": (r.get("primaryLanguage") or {}).get("name", ""), "url": r.get("url", "")} for r in rows]

    def prs(self, slug: str, state: str = "open", limit: int = 40) -> list[dict]:
        state = state if state in ("open", "closed", "merged", "all") else "open"
        rows = self._json("pr", "list", "-R", self.check_slug(slug), "-s", state, "-L", str(limit), "--json",
                          "number,title,state,isDraft,author,headRefName,baseRefName,updatedAt,labels,reviewDecision,"
                          "statusCheckRollup,additions,deletions,changedFiles,url", timeout=40) or []
        for r in rows:
            r["checks"] = rollup(r.pop("statusCheckRollup", None))
            r["author"] = (r.get("author") or {}).get("login", "")
            r["labels"] = [x.get("name", "") for x in r.get("labels") or []]
        return rows

    def pr(self, slug: str, n: int) -> dict:
        d = self._json("pr", "view", str(int(n)), "-R", self.check_slug(slug), "--json",
                       "number,title,body,state,isDraft,author,headRefName,baseRefName,labels,reviewDecision,"
                       "statusCheckRollup,additions,deletions,changedFiles,files,commits,reviews,comments,url,"
                       "mergeStateStatus,createdAt,updatedAt", timeout=40) or {}
        d["checks"] = rollup(d.pop("statusCheckRollup", None))
        d["checks_list"] = []
        d["author"] = (d.get("author") or {}).get("login", "")
        d["labels"] = [x.get("name", "") for x in d.get("labels") or []]
        d["comments"] = [{"author": (c.get("author") or {}).get("login", ""), "body": c.get("body", ""),
                          "at": c.get("createdAt", "")} for c in (d.get("comments") or [])[-10:]]
        d["reviews"] = [{"author": (c.get("author") or {}).get("login", ""), "state": c.get("state", ""),
                         "body": c.get("body", "")} for c in (d.get("reviews") or [])[-10:]]
        d["commits"] = [{"sha": (c.get("oid") or "")[:7], "title": c.get("messageHeadline", "")}
                        for c in (d.get("commits") or [])[-30:]]
        return d

    def pr_diff(self, slug: str, n: int, limit: int = 60000) -> dict:
        text, trunc = clip(self._gh("pr", "diff", str(int(n)), "-R", self.check_slug(slug), timeout=40), limit)
        return {"ok": True, "text": text, "truncated": trunc}

    def issues(self, slug: str, state: str = "open", limit: int = 40) -> list[dict]:
        state = state if state in ("open", "closed", "all") else "open"
        rows = self._json("issue", "list", "-R", self.check_slug(slug), "-s", state, "-L", str(limit), "--json",
                          "number,title,state,author,labels,assignees,updatedAt,comments,url", timeout=40) or []
        for r in rows:
            r["author"] = (r.get("author") or {}).get("login", "")
            r["labels"] = [x.get("name", "") for x in r.get("labels") or []]
            r["assignees"] = [x.get("login", "") for x in r.get("assignees") or []]
            r["comments"] = len(r.get("comments") or [])
        return rows

    def issue(self, slug: str, n: int) -> dict:
        d = self._json("issue", "view", str(int(n)), "-R", self.check_slug(slug), "--json",
                       "number,title,body,state,author,labels,assignees,comments,url,createdAt,updatedAt", timeout=40) or {}
        d["author"] = (d.get("author") or {}).get("login", "")
        d["labels"] = [x.get("name", "") for x in d.get("labels") or []]
        d["assignees"] = [x.get("login", "") for x in d.get("assignees") or []]
        d["comments"] = [{"author": (c.get("author") or {}).get("login", ""), "body": c.get("body", ""),
                          "at": c.get("createdAt", "")} for c in (d.get("comments") or [])[-10:]]
        return d

    def runs(self, slug: str, limit: int = 20) -> list[dict]:
        return self._json("run", "list", "-R", self.check_slug(slug), "-L", str(limit), "--json",
                          "databaseId,displayTitle,status,conclusion,workflowName,headBranch,event,createdAt,url,headSha",
                          timeout=40) or []

    def run_failed_log(self, slug: str, run_id: int, limit: int = 12000) -> dict:
        out = self._gh("run", "view", str(int(run_id)), "-R", self.check_slug(slug), "--log-failed", timeout=60)
        tail = out[-limit:]
        return {"ok": True, "text": tail, "truncated": len(out) > limit}

    # writes: always behind an explicit click in the UI
    def create_pr(self, slug: str, title: str, body: str, base: str, head: str, draft: bool = False) -> dict:
        title = str(title or "").strip()
        if not title:
            raise GitError("A pull request needs a title")
        args = ["pr", "create", "-R", self.check_slug(slug), "--title", title, "--body-file", "-",
                "--base", valid_ref(base), "--head", valid_ref(head)]
        if draft:
            args.append("--draft")
        out = self._gh(*args, input_text=str(body or ""), timeout=60)
        return {"ok": True, "url": out.strip().splitlines()[-1] if out.strip() else ""}

    def comment(self, slug: str, kind: str, n: int, body: str) -> dict:
        if kind not in ("pr", "issue") or not str(body or "").strip():
            raise GitError("Write a comment first")
        self._gh(kind, "comment", str(int(n)), "-R", self.check_slug(slug), "--body-file", "-",
                 input_text=str(body), timeout=40)
        return {"ok": True}

    def create_issue(self, slug: str, title: str, body: str, labels: Optional[list[str]] = None) -> dict:
        title = str(title or "").strip()
        if not title:
            raise GitError("An issue needs a title")
        args = ["issue", "create", "-R", self.check_slug(slug), "--title", title, "--body-file", "-"]
        for lab in labels or []:
            if LABEL_RE.match(str(lab)):
                args += ["--label", str(lab)]
        out = self._gh(*args, input_text=str(body or ""), timeout=40)
        return {"ok": True, "url": out.strip().splitlines()[-1] if out.strip() else ""}


