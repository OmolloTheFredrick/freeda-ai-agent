#!/usr/bin/env python3
"""Freeda GitHub: pull requests, issues, CI and the local repository graph, with Freeda alongside.

A frameless glass window in the same theme as Freeda Code. Everything on GitHub goes through the
``gh`` CLI (see gitkit.GitHub), so Freeda never stores a token. The Local tab works without ``gh``.

What it does
  Overview       repo facts, what needs attention (failing checks, stale or unreviewed PRs, red CI),
                 and a one-click brief from Freeda
  Pull requests  list, checks, review state, files, commits, diff, a Freeda review you can post
  Issues         list, labels, a Freeda triage with a drafted reply you can post, new issue
  Actions        runs, failed log, a Freeda explanation of the failure
  This project   commit graph, branches, worktrees, changes, and a pull request form with a
                 Freeda-written description

Safety: reads are free. The only writes are comment, create pull request and create issue, and each
needs an explicit click. There is no merge, push, close or delete here, by design.

Run it:   python github.py          (uses FREEDA_PROJECT, else the current folder, as "this project")
Keys:     1-5 tabs · / filter · R refresh · ↑↓ move in a list · Esc closes pop-ups
"""
from __future__ import annotations

import os
import sys
import threading
import time
import webbrowser
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from typing import Any, Callable, Optional

import webview

from freeda_app.shared import gitkit

CACHE_TTL = 45.0


def _days_since(iso: str) -> int:
    try:
        dt = datetime.fromisoformat(str(iso).replace("Z", "+00:00"))
        return max(0, int((datetime.now(timezone.utc) - dt).total_seconds() // 86400))
    except Exception:  # noqa: BLE001
        return 0


class Api(gitkit.GitApiMixin):
    """JS-facing API. Every public method returns ``{"ok": bool, ...}`` and never raises."""

    def __init__(self, root: Optional[str] = None) -> None:
        self.root = os.path.realpath(root or os.environ.get("FREEDA_PROJECT") or os.getcwd())
        self.gh = gitkit.GitHub()
        self.win: Any = None
        self._cache: dict = {}
        self._cache_lock = threading.Lock()

    # -- plumbing ---------------------------------------------------------------------------
    def _cached(self, key: tuple, fn: Callable[[], Any], fresh: bool = False, ttl: float = CACHE_TTL) -> Any:
        now = time.time()
        with self._cache_lock:
            hit = self._cache.get(key)
            if hit and not fresh and now - hit[0] < ttl:
                return hit[1]
        val = fn()
        with self._cache_lock:
            self._cache[key] = (time.time(), val)
        return val

    def _forget(self, slug: str) -> None:
        with self._cache_lock:
            for k in [k for k in self._cache if len(k) > 1 and k[1] == slug]:
                self._cache.pop(k, None)

    def _need_gh(self) -> None:
        if not self.gh.available():
            raise gitkit.GitError("The GitHub CLI (gh) is not installed. Install it from cli.github.com, "
                                  "then run: gh auth login")

    def _call(self, fn: Callable[[], Any]) -> dict:
        try:
            res = fn()
        except gitkit.GitError as exc:
            return {"ok": False, "error": str(exc)}
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": f"{type(exc).__name__}: {exc}"[:300]}
        return res if isinstance(res, dict) else {"ok": True, "data": res}

    # -- boot -------------------------------------------------------------------------------
    def boot(self) -> dict:
        def run() -> dict:
            auth = self.gh.auth()
            repo = self._repo_obj()
            st = repo.status()
            slug = ""
            try:
                slug = gitkit.GitHub.slug_for(self.root) if st.get("repo") else ""
            except Exception:  # noqa: BLE001
                slug = ""
            return {"ok": True, "gh": auth,
                    "local": {"path": self.root, "name": os.path.basename(self.root), "repo": bool(st.get("repo")),
                              "branch": st.get("branch", ""), "slug": slug}}
        return self._call(run)

    def set_root(self, path: str) -> dict:
        p = os.path.realpath(os.path.expanduser(str(path or "")))
        if not os.path.isdir(p):
            return {"ok": False, "error": "That folder does not exist"}
        self.root = p
        self._gk_repo = None
        return self.boot()

    def repos(self, fresh: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()
            return {"ok": True, "items": self._cached(("repos",), lambda: self.gh.repos(60), fresh, 300)}
        return self._call(run)

    # -- GitHub reads -------------------------------------------------------------------------
    def overview(self, slug: str, fresh: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()

            def build() -> dict:
                with ThreadPoolExecutor(max_workers=4) as ex:
                    f_repo = ex.submit(self.gh.repo, slug)
                    f_prs = ex.submit(self.gh.prs, slug, "open", 30)
                    f_iss = ex.submit(self.gh.issues, slug, "open", 60)
                    f_runs = ex.submit(self.gh.runs, slug, 12)
                    return {"repo": f_repo.result(), "prs": f_prs.result(), "issues": f_iss.result(),
                            "runs": f_runs.result()}
            data = self._cached(("overview", slug), build, fresh)
            return {"ok": True, **data}
        return self._call(run)

    def prs(self, slug: str, state: str = "open", fresh: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()
            return {"ok": True, "items": self._cached(("prs", slug, state), lambda: self.gh.prs(slug, state, 50), fresh)}
        return self._call(run)

    def pr(self, slug: str, n: int, fresh: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()
            return {"ok": True, "pr": self._cached(("pr", slug, int(n)), lambda: self.gh.pr(slug, n), fresh)}
        return self._call(run)

    def pr_diff(self, slug: str, n: int) -> dict:
        def run() -> dict:
            self._need_gh()
            return self._cached(("prdiff", slug, int(n)), lambda: self.gh.pr_diff(slug, n), False, 120)
        return self._call(run)

    def issues(self, slug: str, state: str = "open", fresh: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()
            return {"ok": True, "items": self._cached(("issues", slug, state), lambda: self.gh.issues(slug, state, 50), fresh)}
        return self._call(run)

    def issue(self, slug: str, n: int, fresh: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()
            return {"ok": True, "issue": self._cached(("issue", slug, int(n)), lambda: self.gh.issue(slug, n), fresh)}
        return self._call(run)

    def runs(self, slug: str, fresh: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()
            return {"ok": True, "items": self._cached(("runs", slug), lambda: self.gh.runs(slug, 30), fresh, 20)}
        return self._call(run)

    def run_log(self, slug: str, run_id: int) -> dict:
        def run() -> dict:
            self._need_gh()
            return self._cached(("runlog", slug, int(run_id)), lambda: self.gh.run_failed_log(slug, run_id), False, 120)
        return self._call(run)

    # -- local project in one call -------------------------------------------------------------
    def local_summary(self, limit: int = 150, branch: str = "") -> dict:
        def run() -> dict:
            repo = self._repo_obj()
            st = repo.status()
            if not st.get("repo"):
                return {"ok": True, "repo": False}
            with ThreadPoolExecutor(max_workers=3) as ex:
                f_log = ex.submit(repo.log, limit, branch)
                f_br = ex.submit(repo.branches)
                f_wt = ex.submit(repo.worktrees)
                log, br, wt = f_log.result(), f_br.result(), f_wt.result()
            return {"ok": True, "repo": True, "status": st, "commits": log.get("commits", []),
                    "branches": br, "worktrees": wt.get("worktrees", [])}
        return self._call(run)

    # -- Freeda ------------------------------------------------------------------------------
    def ai(self, kind: str, slug: str, n: int = 0) -> dict:
        """Run a Freeda action over GitHub data. Everything quoted into the prompt is untrusted data."""
        def run() -> dict:
            self._need_gh()
            if kind == "repo_brief":
                ov = self.overview(slug)
                if not ov.get("ok"):
                    raise gitkit.GitError(ov.get("error", "Could not read the repository"))
                return gitkit.ai_run("git.repo_brief", self._brief_facts(ov), "utility")
            if kind == "pr_review":
                p = self.gh.pr(slug, n)
                diff = self.gh.pr_diff(slug, n, 14000)
                files = "\n".join(f"- {f.get('path')} (+{f.get('additions', 0)} -{f.get('deletions', 0)})" for f in (p.get("files") or [])[:40])
                ck = p.get("checks") or {}
                ctx = (f"Pull request #{p.get('number')}: {p.get('title')}\nAuthor: {p.get('author')}; "
                       f"{p.get('headRefName')} into {p.get('baseRefName')}; checks: {ck.get('pass', 0)} passing, "
                       f"{ck.get('fail', 0)} failing, {ck.get('pending', 0)} pending\n\nDescription:\n"
                       f"{(p.get('body') or '')[:3000]}\n\nFiles:\n{files}\n\nDiff:\n{diff.get('text', '')}")
                return {**gitkit.ai_run("git.pr_review", ctx, "main"), "truncated": bool(diff.get("truncated"))}
            if kind == "issue_triage":
                i = self.gh.issue(slug, n)
                thread = "\n\n".join(f"{c.get('author')}: {c.get('body', '')[:1200]}" for c in (i.get("comments") or [])[-6:])
                ctx = (f"Issue #{i.get('number')}: {i.get('title')}\nAuthor: {i.get('author')}; labels: "
                       f"{', '.join(i.get('labels') or []) or 'none'}; assignees: {', '.join(i.get('assignees') or []) or 'none'}\n\n"
                       f"{(i.get('body') or '')[:4000]}\n\nRecent comments:\n{thread or '(none)'}")
                return gitkit.ai_run("git.issue_triage", ctx, "utility")
            if kind == "ci_failure":
                log = self.gh.run_failed_log(slug, n)
                row = next((r for r in self.gh.runs(slug, 30) if r.get("databaseId") == n), {})
                ctx = (f"Workflow: {row.get('workflowName', '')}; run: {row.get('displayTitle', '')}; branch: "
                       f"{row.get('headBranch', '')}; event: {row.get('event', '')}\n\nFailed log (tail):\n{log.get('text', '')}")
                return {**gitkit.ai_run("git.ci_failure", ctx, "main"), "truncated": bool(log.get("truncated"))}
            raise gitkit.GitError(f"Unknown action {kind}")
        return self._call(run)

    @staticmethod
    def _brief_facts(ov: dict) -> str:
        repo = ov.get("repo") or {}
        lines = [f"Repository {repo.get('slug')}: {'private' if repo.get('private') else 'public'}, default branch "
                 f"{repo.get('default_branch')}, language {repo.get('language') or 'unknown'}, {repo.get('stars', 0)} stars, "
                 f"last push {_days_since(repo.get('pushed', ''))} days ago."]
        prs = ov.get("prs") or []
        lines.append(f"{len(prs)} open pull requests:")
        for p in prs[:15]:
            ck = p.get("checks") or {}
            lines.append(f"- #{p.get('number')} {p.get('title')!r} by {p.get('author')}"
                         f"{' (draft)' if p.get('isDraft') else ''}; checks {ck.get('pass', 0)} passing/{ck.get('fail', 0)} failing/"
                         f"{ck.get('pending', 0)} pending; review {p.get('reviewDecision') or 'none'}; "
                         f"updated {_days_since(p.get('updatedAt', ''))} days ago")
        iss = ov.get("issues") or []
        lines.append(f"{len(iss)} open issues; unassigned: {sum(1 for i in iss if not i.get('assignees'))}.")
        for i in iss[:8]:
            lines.append(f"- #{i.get('number')} {i.get('title')!r}; {i.get('comments', 0)} comments; "
                         f"updated {_days_since(i.get('updatedAt', ''))} days ago")
        runs = ov.get("runs") or []
        bad = [r for r in runs if str(r.get("conclusion")) == "failure"]
        lines.append(f"Recent CI: {len(runs)} runs, {len(bad)} failed.")
        for r in bad[:5]:
            lines.append(f"- failed: {r.get('workflowName')} on {r.get('headBranch')} ({_days_since(r.get('createdAt', ''))} days ago)")
        return "\n".join(lines)

    # -- explicit writes ---------------------------------------------------------------------------
    def post_comment(self, slug: str, kind: str, n: int, body: str) -> dict:
        def run() -> dict:
            self._need_gh()
            res = self.gh.comment(slug, "pr" if kind == "pr" else "issue", n, body)
            self._forget(slug)
            return res
        return self._call(run)

    def create_pr(self, slug: str, title: str, body: str, base: str, head: str, draft: bool = False) -> dict:
        def run() -> dict:
            self._need_gh()
            res = self.gh.create_pr(slug, title, body, base, head, bool(draft))
            self._forget(slug)
            return res
        return self._call(run)

    def create_issue(self, slug: str, title: str, body: str, labels: Optional[list] = None) -> dict:
        def run() -> dict:
            self._need_gh()
            res = self.gh.create_issue(slug, title, body, list(labels or []))
            self._forget(slug)
            return res
        return self._call(run)

    def open_url(self, url: str) -> dict:
        u = str(url or "")
        if not (u.startswith("https://github.com/") or u.startswith("https://cli.github.com")):
            return {"ok": False, "error": "Only github.com links open from here"}
        try:
            webbrowser.open(u)
        except Exception as exc:  # noqa: BLE001
            return {"ok": False, "error": str(exc)}
        return {"ok": True}

    # -- window -----------------------------------------------------------------------------------
    def minimize(self) -> None:
        if self.win:
            self.win.minimize()

    def close(self) -> None:
        # A pywebview ``js_api`` call runs on a worker thread and returns through the
        # main run loop; destroying the window first stops that loop before the call
        # can return and the process hangs with the window gone (the large orb's old
        # bug). Let the call return, then tear down.
        win = self.win
        if win:
            threading.Timer(0.3, win.destroy).start()


_PAGE_TEMPLATE = r"""<!DOCTYPE html>
<html lang="en"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>Freeda GitHub</title>
<style>
*{box-sizing:border-box}
:root{--h:214;--text:#eaf1ff;--dim:#8ea0c4;--faint:#55658a;--acc:#8ab4ff;--ah:hsl(var(--h),100%,78%);--line:rgba(90,140,230,.2);--hi:rgba(120,180,255,.5);--card:rgba(255,255,255,.04);--mono:"SF Mono",ui-monospace,Menlo,Consolas,monospace}
html,body{margin:0;height:100%;background:transparent;color:var(--text);font:12.5px/1.45 -apple-system,BlinkMacSystemFont,"SF Pro Text","Helvetica Neue",sans-serif;overflow:hidden;-webkit-user-select:none;user-select:none}
button{font:inherit;color:inherit;background:none;border:0;cursor:pointer;padding:0}
input,textarea,select{font:inherit;color:var(--text)}
::-webkit-scrollbar{width:5px;height:5px}::-webkit-scrollbar-thumb{background:#2a3146;border-radius:3px}
#win{position:absolute;inset:0;display:grid;grid-template-rows:46px minmax(0,1fr) 24px;border-radius:18px;overflow:hidden;background:radial-gradient(120% 90% at 15% 0%,rgba(16,28,60,.8),rgba(6,10,22,.82) 62%);border:1px solid rgba(80,130,220,.3);box-shadow:0 0 30px rgba(30,90,200,.2),inset 0 0 0 1px rgba(255,255,255,.02);-webkit-backdrop-filter:blur(18px);backdrop-filter:blur(18px)}
header{display:flex;align-items:center;gap:4px;border-bottom:1px solid var(--line);padding:0 10px 0 12px}
#rp{display:flex;align-items:center;gap:8px;padding:5px 12px;border-radius:999px;border:1px solid var(--line);color:var(--text);max-width:280px;min-width:0}
#rp:hover{border-color:var(--hi);background:rgba(138,180,255,.08)}
#rp b{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}#rp i{font-style:normal;color:var(--acc)}#rp small{color:var(--faint);font-size:10px}
#tabs{display:flex;gap:2px;margin-left:8px}
.hb{padding:4px 12px;border-radius:999px;color:var(--dim);font-size:11.5px;border:1px solid transparent;white-space:nowrap}
.hb:hover{color:var(--text);border-color:var(--line)}.hb.on{color:var(--text);border-color:rgba(138,180,255,.35);background:rgba(138,180,255,.1)}
.hb em{font:10px var(--mono);font-style:normal;color:var(--acc);margin-left:6px}.hb em.bad{color:#f87171}
#drag{flex:1;align-self:stretch;min-width:30px}
.tb{min-width:26px;height:26px;padding:0 6px;border-radius:7px;color:var(--dim);font-size:13px}.tb:hover{color:var(--text);background:rgba(138,180,255,.1)}
.tb.spin{animation:sp .9s linear infinite}@keyframes sp{to{transform:rotate(360deg)}}
#who{font-size:11px;color:var(--faint);margin-right:4px}
footer{display:flex;align-items:center;gap:12px;border-top:1px solid var(--line);padding:0 14px;color:var(--faint);font-size:10.5px}footer .sp{flex:1}footer b{font-weight:400;color:var(--dim)}
#main{min-height:0;overflow:hidden;position:relative}
.ms{display:grid;grid-template-columns:minmax(300px,420px) minmax(0,1fr);height:100%}
.pane{min-width:0;min-height:0;display:flex;flex-direction:column}
.pane+.pane{border-left:1px solid var(--line)}
.scr{overflow:auto;min-height:0;flex:1}
.bar{display:flex;align-items:center;gap:6px;padding:10px 12px 8px;flex-wrap:wrap}
.bar .sp{flex:1}
.chip{padding:3px 11px;border-radius:999px;color:var(--dim);font-size:11.5px;border:1px solid transparent}.chip:hover{color:var(--text)}.chip.on{color:var(--text);border-color:rgba(138,180,255,.3);background:rgba(138,180,255,.1)}
.fi{flex:1;min-width:110px;background:rgba(0,0,0,.22);border:1px solid var(--line);border-radius:999px;padding:4px 12px;font:11.5px var(--mono);outline:0;-webkit-user-select:text;user-select:text}.fi:focus{border-color:var(--hi)}.fi::placeholder{color:var(--faint)}
.gb.sm{padding:3px 11px}
.row{display:flex;align-items:flex-start;gap:10px;margin:1px 6px;padding:9px 10px;border-radius:10px;cursor:pointer;min-width:0}
.row:hover{background:rgba(138,180,255,.07)}.row.on{background:rgba(138,180,255,.13);box-shadow:inset 0 0 0 1px rgba(138,180,255,.25)}
.sd{flex:none;width:9px;height:9px;border-radius:50%;margin-top:5px;border:1.5px solid var(--dim)}
.sd.open,.sd.success{background:#86efac;border-color:#86efac}.sd.draft,.sd.queued,.sd.skipped,.sd.neutral{background:transparent;border-color:#8ea0c4}
.sd.merged{background:#c4b5fd;border-color:#c4b5fd}.sd.closed,.sd.failure,.sd.timed_out,.sd.cancelled,.sd.startup_failure{background:#f87171;border-color:#f87171}
.sd.in_progress,.sd.pending{background:#fcd34d;border-color:#fcd34d;animation:pu 1.4s ease-in-out infinite}@keyframes pu{50%{opacity:.35}}
.rt{min-width:0;flex:1}.rt b{display:block;font-weight:500;font-size:12.5px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}
.rt small{display:block;color:var(--faint);font-size:11px;overflow:hidden;text-overflow:ellipsis;white-space:nowrap;margin-top:1px}
.rt small code,.mt code{font:10.5px var(--mono);color:var(--dim)}
.rs{flex:none;display:flex;flex-direction:column;align-items:flex-end;gap:3px;font:10.5px var(--mono);color:var(--faint)}
.lb{display:inline-block;margin-right:4px;padding:0 7px;border-radius:999px;border:1px solid var(--line);font-size:10px;line-height:16px;color:var(--dim)}
.empty{padding:28px 18px;color:var(--faint);line-height:1.65;font-size:12px}.empty b{color:var(--dim);font-weight:500}
.dh{padding:16px 20px 10px}.dh h2{margin:0 0 6px;font-size:17px;font-weight:500;line-height:1.3;-webkit-user-select:text;user-select:text}
.mt{display:flex;flex-wrap:wrap;gap:6px 14px;color:var(--dim);font-size:11.5px;align-items:center}
.st{display:inline-flex;align-items:center;gap:6px;padding:2px 10px;border-radius:999px;border:1px solid var(--line);font-size:11px}
.st.open{color:#86efac;border-color:rgba(134,239,172,.35)}.st.merged{color:#c4b5fd;border-color:rgba(196,181,253,.35)}.st.closed{color:#fca5a5;border-color:rgba(248,113,113,.35)}.st.draft{color:var(--dim)}
.sec{padding:6px 20px 2px;margin-top:10px;font-size:11px;color:var(--faint);display:flex;align-items:center;gap:8px}.sec b{font-weight:500;color:var(--dim)}.sec .sp{flex:1}
.body{padding:4px 20px 8px;line-height:1.6;white-space:pre-wrap;word-break:break-word;color:#cfdcff;-webkit-user-select:text;user-select:text}
.body code{font:11px var(--mono);background:rgba(0,0,0,.3);border:1px solid var(--line);border-radius:5px;padding:0 4px;color:#9fd3ff}
.acts{display:flex;gap:6px;flex-wrap:wrap;padding:8px 20px}
.tl{position:relative;margin:2px 20px 6px 24px}.tl::before{content:'';position:absolute;left:3px;top:9px;bottom:9px;width:1px;background:linear-gradient(rgba(90,140,230,.4),rgba(90,140,230,.06))}
.tl div{position:relative;display:flex;gap:10px;align-items:center;height:24px;padding-left:18px;white-space:nowrap}
.tl div::before{content:'';position:absolute;left:0;top:8px;width:8px;height:8px;border-radius:50%;border:1.5px solid #6a80b8;background:#08101f}
.tl code{font:10.5px var(--mono);color:var(--acc)}.tl span{overflow:hidden;text-overflow:ellipsis}
.fl{margin:0 14px}.fl div{display:flex;align-items:center;gap:8px;height:24px;padding:0 6px;border-radius:7px;font-size:12px;min-width:0}.fl div:hover{background:rgba(138,180,255,.07)}
.fl .p{overflow:hidden;text-overflow:ellipsis;white-space:nowrap;flex:1;min-width:0;color:var(--text)}.fl .bars{font:9px var(--mono);letter-spacing:1px;flex:none}.bars .a{color:#86efac}.bars .d{color:#f87171}.bars .z{color:#2a3558}
.cm{margin:0 20px 8px;padding:8px 12px;border-radius:10px;background:var(--card);border:1px solid var(--line)}
.cm .who{font-size:11px;color:var(--dim);margin-bottom:3px}.cm .who b{color:var(--text);font-weight:500}.cm .tx{white-space:pre-wrap;word-break:break-word;line-height:1.55;-webkit-user-select:text;user-select:text}
.cmt{margin:6px 20px 16px}.cmt textarea{width:100%;min-height:78px;resize:vertical;background:rgba(0,0,0,.25);border:1px solid var(--line);border-radius:10px;padding:8px 11px;outline:0;line-height:1.5;-webkit-user-select:text;user-select:text}.cmt textarea:focus{border-color:var(--hi)}
.cmt .gca{display:flex;gap:6px;margin-top:7px;justify-content:flex-end}
.aic.big{margin:8px 20px}.aic.big .aib{max-height:360px}
.gdf.big{margin:0 20px 10px;border:1px solid var(--line);border-radius:10px;background:rgba(0,0,0,.2);max-height:420px;padding:6px 0}
.ov{display:grid;grid-template-columns:minmax(0,1.15fr) minmax(0,1fr);gap:0;height:100%}
.ovh{padding:20px 22px 6px}.ovh h1{margin:0;font-size:21px;font-weight:400;letter-spacing:.2px;-webkit-user-select:text;user-select:text}.ovh p{margin:6px 0 10px;color:var(--dim);line-height:1.55;max-width:60ch}
.ovh .mt{margin-top:4px}.num{font:11.5px var(--mono);color:var(--text)}
.att{margin:4px 14px}.att div{display:flex;gap:10px;align-items:flex-start;padding:7px 8px;border-radius:9px;cursor:pointer;min-width:0}.att div:hover{background:rgba(138,180,255,.07)}
.att i{flex:none;width:7px;height:7px;border-radius:50%;margin-top:6px}.att i.r{background:#f87171}.att i.a{background:#fcd34d}.att i.b{background:var(--acc)}
.att span{overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.att small{display:block;color:var(--faint);font-size:11px}
.loc{display:grid;grid-template-columns:minmax(0,1fr) minmax(300px,360px);height:100%}
.gkw{margin:0 6px}
.card{margin:6px 12px 10px;border:1px solid var(--line);border-radius:12px;background:var(--card);padding:10px 12px}
.card h3{margin:0 0 6px;font-size:12px;font-weight:500;color:var(--dim)}
.card .fi,.card textarea,.card select{width:100%;background:rgba(0,0,0,.25);border:1px solid var(--line);border-radius:9px;padding:6px 10px;outline:0;font-size:12px;-webkit-user-select:text;user-select:text;margin-bottom:6px;display:block}
.card textarea{min-height:110px;resize:vertical;line-height:1.5}.card .fi:focus,.card textarea:focus,.card select:focus{border-color:var(--hi)}
.card label{display:flex;align-items:center;gap:7px;color:var(--dim);font-size:11.5px;margin:2px 0 8px}
.warn{color:#fcd34d;font-size:11.5px;line-height:1.5;margin-bottom:8px}
.fr{display:flex;gap:6px;align-items:center;flex-wrap:wrap}
#pop{position:absolute;left:12px;top:48px;width:360px;max-height:70%;display:none;flex-direction:column;border:1px solid var(--line);border-radius:14px;background:rgba(8,14,32,.97);box-shadow:0 12px 40px rgba(0,0,0,.5);z-index:20;overflow:hidden}
#pop .fi{margin:10px;flex:none;border-radius:10px}
#pop .pi{display:flex;gap:10px;align-items:baseline;padding:7px 14px;cursor:pointer;min-width:0}.pi:hover,.pi.on{background:rgba(138,180,255,.1)}.pi b{font-weight:500;overflow:hidden;text-overflow:ellipsis;white-space:nowrap}.pi small{color:var(--faint);font-size:10.5px;margin-left:auto;white-space:nowrap}
#modal{position:absolute;inset:0;display:none;align-items:center;justify-content:center;background:rgba(2,6,16,.6);z-index:30}
#modal .card{width:min(520px,92%);margin:0;background:rgba(8,14,32,.98);padding:16px 18px}
#toast{position:absolute;left:50%;bottom:34px;transform:translateX(-50%);padding:7px 14px;border-radius:999px;background:rgba(10,16,38,.97);border:1px solid var(--line);font-size:11.5px;opacity:0;pointer-events:none;transition:opacity .2s;z-index:40;max-width:80%;text-align:center}
#toast.bad{color:#fca5a5;border-color:rgba(248,113,113,.4)}
/*GITKIT_CSS*/
</style></head><body>
<div id="win">
 <header>
  <button id="rp" title="Switch repository"><i>⎇</i><b id="rpn">…</b><small>▾</small></button>
  <div id="tabs"></div>
  <div id="drag" class="pywebview-drag-region"></div>
  <span id="who"></span><button class="tb" id="rf" title="Refresh (R)">↻</button><button class="tb" id="mn" title="Minimize">–</button><button class="tb" id="cl" title="Close"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button>
 </header>
 <div id="main"></div>
 <footer><span id="fl">Starting…</span><span class="sp"></span><span id="fr"></span></footer>
</div>
<div id="pop"><input class="fi" id="pq" placeholder="Find a repository…" spellcheck="false" autocomplete="off"><div class="scr" id="pl"></div></div>
<div id="modal"><div class="card" id="mc"></div></div>
<div id="toast"></div>
<script>
/*GITKIT_JS*/
const $=s=>document.getElementById(s),esc=gkE;
const api=()=>window.pywebview&&window.pywebview.api;
const call=async(n,...a)=>{const x=api();if(!x||!x[n])return{ok:false,error:'This page needs the Freeda backend'};try{return await x[n](...a)}catch(e){return{ok:false,error:String(e&&e.message||e)}}};
const relIso=s=>{const t=Date.parse(s);return t?gkRel(Math.floor(t/1000)):''};
const S={gh:null,local:null,slug:'',repos:[],tab:'overview',ov:null,
 prs:{state:'open',items:null,q:'',sel:0,d:null,diff:null},iss:{state:'open',items:null,q:'',sel:0,d:null},
 runs:{items:null,sel:0,log:null},loc:{data:null,sel:'',detail:null,diff:null,filter:''},ai:{},busy:{},pf:{title:'',body:'',base:'',draft:false}};
let tt=0;
function toast(t,bad){const e=$('toast');e.textContent=bad?gkNice(t):t;e.className=bad?'bad':'';e.style.opacity=1;clearTimeout(tt);tt=setTimeout(()=>e.style.opacity=0,bad?6500:2400)}
const hasGH=()=>S.gh&&S.gh.available&&S.gh.authed;
function needGH(){if(!S.gh||!S.gh.available)return'<div class="empty"><b>The GitHub CLI is not installed.</b><br>Install <code>gh</code> from cli.github.com, then run <code>gh auth login</code> in a terminal. “This project” works without it.</div>';
 if(!S.gh.authed)return'<div class="empty"><b>Not signed in to GitHub.</b><br>Run <code>gh auth login</code> in a terminal, then press R. Freeda uses your <code>gh</code> sign-in and never stores a token.</div>';
 if(!S.slug)return'<div class="empty"><b>No repository selected.</b><br>Pick one from the menu at the top left.</div>';return''}
const bar=(a,d)=>{const t=a+d;if(!t)return'';const g=Math.round(5*a/t);return'<span class="bars"><span class="a">'+'■'.repeat(g)+'</span><span class="d">'+'■'.repeat(5-g)+'</span></span>'};
const lbls=l=>(l||[]).slice(0,4).map(x=>'<span class="lb">'+esc(x)+'</span>').join('');
const prState=p=>p.state==='MERGED'?'merged':p.state==='CLOSED'?'closed':p.isDraft?'draft':'open';
const rv=d=>({APPROVED:'Approved',CHANGES_REQUESTED:'Changes requested',REVIEW_REQUIRED:'Review required'})[d]||'';
const mergeText=s=>({CLEAN:'Ready to merge',DIRTY:'Has merge conflicts',BEHIND:'Behind the base branch',BLOCKED:'Blocked by required checks or reviews',UNSTABLE:'Some checks are failing',HAS_HOOKS:'Ready to merge',DRAFT:'Draft'})[s]||'';
const body=t=>'<div class="body">'+(t&&t.trim()?gkAIHTML((t.length>2500?t.slice(0,2500)+'…':t)):'<span style="color:var(--faint)">No description.</span>')+'</div>';
const aiBox=(k,title,use)=>{const a=S.ai[k];return a?'<div class="aic big"><div class="aih"><span><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> '+esc(title)+(a.truncated?' (long input, partly read)':'')+'</span><button data-a="copy" data-k="'+k+'">Copy</button>'+(use?'<button data-a="useai" data-k="'+k+'">Use as comment</button>':'')+'</div><div class="aib">'+gkAIHTML(a.text)+'</div></div>':''};
const aiBtn=(a,label,k,extra)=>'<button class="gb ai" data-a="'+a+'" '+(extra||'')+(S.busy[k]?' disabled':'')+'>'+(S.busy[k]?'<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Thinking…':label)+'</button>';
/* ---------- header ---------- */
const TABS=[['overview','Overview'],['prs','Pull requests'],['issues','Issues'],['runs','Actions'],['local','This project']];
function renderHead(){const cnt={prs:S.ov&&S.ov.prs?S.ov.prs.length:null,issues:S.ov&&S.ov.issues?S.ov.issues.length:null};
 const failing=S.ov&&S.ov.runs?S.ov.runs.filter(r=>r.conclusion==='failure').length:0;
 $('tabs').innerHTML=TABS.map(([k,l],i)=>'<button class="hb'+(S.tab===k?' on':'')+'" data-t="'+k+'" title="'+(i+1)+'">'+l+(cnt[k]!=null?'<em>'+cnt[k]+'</em>':'')+(k==='runs'&&failing?'<em class="bad">'+failing+'</em>':'')+'</button>').join('');
 $('rpn').textContent=S.slug||(S.local&&S.local.name)||'No repository';
 $('who').textContent=S.gh&&S.gh.user?'@'+S.gh.user:'';
 $('fl').innerHTML=S.gh&&S.gh.available?(S.gh.authed?'Signed in as <b>'+esc(S.gh.user||'?')+'</b>':'<b>Not signed in</b>, run gh auth login'):'<b>GitHub CLI not found</b>, local features only'}
/* ---------- views ---------- */
function viewOverview(){const g=needGH();if(g)return g;if(!S.ov)return'<div class="empty">Loading the repository…</div>';
 const o=S.ov,r=o.repo||{},prs=o.prs||[],iss=o.issues||[],runs=o.runs||[],items=[];
 prs.forEach(p=>{const c=p.checks||{},age=Math.floor((Date.now()-Date.parse(p.updatedAt))/864e5);
  if(c.fail>0)items.push(['r','#'+p.number+' '+p.title,'Checks are failing ('+c.fail+')','prs',p.number]);
  else if(p.reviewDecision==='CHANGES_REQUESTED')items.push(['a','#'+p.number+' '+p.title,'Changes were requested','prs',p.number]);
  else if(!p.isDraft&&p.reviewDecision==='REVIEW_REQUIRED')items.push(['b','#'+p.number+' '+p.title,'Waiting for a review','prs',p.number]);
  if(age>=14&&!p.isDraft)items.push(['a','#'+p.number+' '+p.title,'No activity for '+age+' days','prs',p.number])});
 runs.filter(x=>x.conclusion==='failure'&&x.headBranch===r.default_branch).slice(0,3).forEach(x=>items.push(['r',x.workflowName+' failed on '+x.headBranch,relIso(x.createdAt)+' ago','runs',x.databaseId]));
 const un=iss.filter(i=>!(i.assignees||[]).length).length;if(un)items.push(['b',un+' open issue'+(un>1?'s have':' has')+' no assignee','Triage them in Issues','issues',0]);
 const ai=S.ai['brief'];
 return'<div class="ov"><div class="pane"><div class="scr"><div class="ovh"><h1>'+esc(r.slug||S.slug)+'</h1><p>'+esc(r.description||'No description.')+'</p><div class="mt"><span>'+(r.private?'Private':'Public')+'</span>'+(r.language?'<span>'+esc(r.language)+'</span>':'')+'<span>default <code>'+esc(r.default_branch||'')+'</code></span><span><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="m12 2 3.09 6.26L22 9.27l-5 4.87 1.18 6.88L12 17.77l-6.18 3.25L7 14.14 2 9.27l6.91-1.01L12 2z"/></svg> <span class="num">'+(r.stars||0)+'</span></span><span>⑂ <span class="num">'+(r.forks||0)+'</span></span><span>pushed '+relIso(r.pushed)+' ago</span></div></div>'
  +'<div class="acts">'+aiBtn('brief','<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Brief me','brief')+'<button class="gb" data-a="openrepo">Open on GitHub</button></div>'
  +(ai?'<div class="aic big"><div class="aih"><span><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Where things stand</span><button data-a="copy" data-k="brief">Copy</button></div><div class="aib">'+gkAIHTML(ai.text)+'</div></div>':'')
  +'<div class="sec"><b>Needs attention</b><span>'+items.length+'</span></div><div class="att">'+(items.map(x=>'<div data-a="goto" data-tab="'+x[3]+'" data-n="'+x[4]+'"><i class="'+x[0]+'"></i><span>'+esc(x[1])+'<small>'+esc(x[2])+'</small></span></div>').join('')||'<div style="cursor:default;color:var(--faint)">Nothing needs you right now.</div>')+'</div></div></div>'
  +'<div class="pane"><div class="sec" style="margin-top:14px"><b>Recent runs</b></div><div class="scr">'+(runs.slice(0,8).map(x=>runRow(x,false)).join('')||'<div class="empty">No workflow runs.</div>')
  +'<div class="sec"><b>Open pull requests</b><span>'+prs.length+'</span></div>'+(prs.slice(0,6).map(p=>prRow(p,false)).join('')||'<div class="empty">None open.</div>')+'</div></div></div>'}
function prRow(p,sel){const c=p.checks||{};return'<div class="row'+(sel&&S.prs.sel===p.number?' on':'')+'" data-a="selpr" data-n="'+p.number+'"><i class="sd '+prState(p)+'"></i><div class="rt"><b>'+esc(p.title)+'</b><small>#'+p.number+' '+esc(p.author)+' · <code>'+esc(p.headRefName)+'</code> → <code>'+esc(p.baseRefName)+'</code> · '+relIso(p.updatedAt)+' ago</small></div><div class="rs"><span>'+gkChecks(c)+'</span><span class="fs"><span class="a">+'+(p.additions||0)+'</span><span class="d">−'+(p.deletions||0)+'</span></span></div></div>'}
function runRow(x,sel){const st=x.status!=='completed'?x.status:x.conclusion||'neutral';return'<div class="row'+(sel&&S.runs.sel===x.databaseId?' on':'')+'" data-a="selrun" data-n="'+x.databaseId+'"><i class="sd '+esc(st)+'"></i><div class="rt"><b>'+esc(x.workflowName)+'</b><small>'+esc(x.displayTitle)+' · <code>'+esc(x.headBranch)+'</code> · '+esc(x.event)+'</small></div><div class="rs"><span>'+relIso(x.createdAt)+'</span></div></div>'}
function listPane(kind,st,states,rows,extra){return'<div class="pane"><div class="bar">'+states.map(s=>'<button class="chip'+(st.state===s?' on':'')+'" data-a="state" data-k="'+kind+'" data-s="'+s+'">'+s[0].toUpperCase()+s.slice(1)+'</button>').join('')+'<span class="sp"></span>'+(extra||'')+'</div><div class="bar" style="padding-top:0"><input class="fi" id="flt" placeholder="Filter… ( / )" value="'+esc(st.q)+'" spellcheck="false" autocomplete="off"></div><div class="scr" id="ml">'+rows+'</div></div>'}
const fq=(items,q,fields)=>q?items.filter(i=>fields.some(f=>String(i[f]||'').toLowerCase().includes(q.toLowerCase()))):items;
function viewPRs(){const g=needGH();if(g)return g;const s=S.prs;if(!s.items)return'<div class="empty">Loading pull requests…</div>';
 const list=fq(s.items,s.q,['title','author','headRefName','number']);
 return'<div class="ms">'+listPane('prs',s,['open','merged','closed','all'],list.map(p=>prRow(p,true)).join('')||'<div class="empty">No pull requests here.</div>')+'<div class="pane"><div class="scr" id="md">'+detailPR()+'</div></div></div>'}
function detailPR(){const s=S.prs;if(!s.sel)return'<div class="empty"><b>Pick a pull request.</b><br>You will see its checks, files and commits, and Freeda can review it for you.</div>';
 const p=s.d;if(!p)return'<div class="empty">Loading #'+s.sel+'…</div>';const st=prState(p),c=p.checks||{};
 const files=(p.files||[]).map(f=>'<div title="'+esc(f.path)+'"><span class="p">'+esc(f.path)+'</span><span class="fs"><span class="a">+'+(f.additions||0)+'</span><span class="d">−'+(f.deletions||0)+'</span></span>'+bar(f.additions||0,f.deletions||0)+'</div>').join('');
 const rvs=(p.reviews||[]).filter(r=>r.state!=='COMMENTED'||r.body).map(r=>'<div class="cm"><div class="who"><b>'+esc(r.author)+'</b> '+esc((r.state||'').toLowerCase().replace('_',' '))+'</div><div class="tx">'+gkAIHTML((r.body||'').slice(0,1500))+'</div></div>').join('');
 const cms=(p.comments||[]).map(r=>'<div class="cm"><div class="who"><b>'+esc(r.author)+'</b> '+relIso(r.at)+' ago</div><div class="tx">'+gkAIHTML((r.body||'').slice(0,1500))+'</div></div>').join('');
 return'<div class="dh"><h2>'+esc(p.title)+' <span style="color:var(--faint);font-weight:400">#'+p.number+'</span></h2><div class="mt"><span class="st '+st+'">'+st[0].toUpperCase()+st.slice(1)+'</span><span>'+esc(p.author)+'</span><span><code>'+esc(p.headRefName)+'</code> → <code>'+esc(p.baseRefName)+'</code></span>'
  +(c.total?'<span>'+gkChecks(c)+' '+c.pass+'/'+c.total+' checks</span>':'')+(rv(p.reviewDecision)?'<span>'+rv(p.reviewDecision)+'</span>':'')+(mergeText(p.mergeStateStatus)?'<span>'+mergeText(p.mergeStateStatus)+'</span>':'')+'</div><div class="mt" style="margin-top:6px">'+lbls(p.labels)+'</div></div>'
  +'<div class="acts">'+aiBtn('review','<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Review this pull request','review:'+p.number)+'<button class="gb" data-a="diff">'+(s.diff?'Hide diff':'View diff')+'</button><button class="gb" data-a="open" data-u="'+esc(p.url)+'">Open on GitHub</button></div>'
  +aiBox('review:'+p.number,'Review',1)+(s.diff?'<pre class="gdf big">'+gkDiffHTML(s.diff.text)+(s.diff.truncated?'<span class="m">… diff truncated</span>':'')+'</pre>':'')
  +'<div class="sec"><b>Description</b></div>'+body(p.body)
  +'<div class="sec"><b>Commits</b><span>'+(p.commits||[]).length+'</span></div><div class="tl">'+(p.commits||[]).map(x=>'<div><code>'+esc(x.sha)+'</code><span>'+esc(x.title)+'</span></div>').join('')+'</div>'
  +'<div class="sec"><b>Files</b><span>'+(p.files||[]).length+'</span></div><div class="fl">'+files+'</div>'
  +(rvs?'<div class="sec"><b>Reviews</b></div>'+rvs:'')+(cms?'<div class="sec"><b>Conversation</b></div>'+cms:'')
  +'<div class="cmt"><textarea id="cmt" placeholder="Leave a comment… (nothing is posted until you press Send)"></textarea><div class="gca"><button class="gb pri" data-a="comment" data-kind="pr">Send comment</button></div></div>'}
function viewIssues(){const g=needGH();if(g)return g;const s=S.iss;if(!s.items)return'<div class="empty">Loading issues…</div>';
 const list=fq(s.items,s.q,['title','author','number']);
 return'<div class="ms">'+listPane('issues',s,['open','closed','all'],list.map(i=>'<div class="row'+(s.sel===i.number?' on':'')+'" data-a="seliss" data-n="'+i.number+'"><i class="sd '+(i.state==='CLOSED'?'closed':'open')+'"></i><div class="rt"><b>'+esc(i.title)+'</b><small>#'+i.number+' '+esc(i.author)+' · '+relIso(i.updatedAt)+' ago'+(i.comments?' · '+i.comments+' comment'+(i.comments>1?'s':''):'')+'</small>'+(i.labels.length?'<small style="margin-top:3px">'+lbls(i.labels)+'</small>':'')+'</div></div>').join('')||'<div class="empty">No issues here.</div>','<button class="gb pri sm" data-a="newissue">New issue</button>')+'<div class="pane"><div class="scr" id="md">'+detailIssue()+'</div></div></div>'}
function detailIssue(){const s=S.iss;if(!s.sel)return'<div class="empty"><b>Pick an issue.</b><br>Freeda can triage it: what is asked, suggested labels and priority, and a reply you can edit and post.</div>';
 const i=s.d;if(!i)return'<div class="empty">Loading #'+s.sel+'…</div>';
 const cms=(i.comments||[]).map(r=>'<div class="cm"><div class="who"><b>'+esc(r.author)+'</b> '+relIso(r.at)+' ago</div><div class="tx">'+gkAIHTML((r.body||'').slice(0,1500))+'</div></div>').join('');
 return'<div class="dh"><h2>'+esc(i.title)+' <span style="color:var(--faint);font-weight:400">#'+i.number+'</span></h2><div class="mt"><span class="st '+(i.state==='CLOSED'?'closed':'open')+'">'+(i.state==='CLOSED'?'Closed':'Open')+'</span><span>'+esc(i.author)+'</span><span>opened '+relIso(i.createdAt)+' ago</span>'+((i.assignees||[]).length?'<span>assigned to '+esc(i.assignees.join(', '))+'</span>':'<span>unassigned</span>')+'</div><div class="mt" style="margin-top:6px">'+lbls(i.labels)+'</div></div>'
  +'<div class="acts">'+aiBtn('triage','<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Triage this issue','triage:'+i.number)+'<button class="gb" data-a="open" data-u="'+esc(i.url)+'">Open on GitHub</button></div>'+aiBox('triage:'+i.number,'Triage',1)
  +'<div class="sec"><b>Description</b></div>'+body(i.body)+(cms?'<div class="sec"><b>Conversation</b><span>'+(i.comments||[]).length+'</span></div>'+cms:'')
  +'<div class="cmt"><textarea id="cmt" placeholder="Write a reply… (nothing is posted until you press Send)"></textarea><div class="gca"><button class="gb pri" data-a="comment" data-kind="issue">Send reply</button></div></div>'}
function viewRuns(){const g=needGH();if(g)return g;const s=S.runs;if(!s.items)return'<div class="empty">Loading workflow runs…</div>';
 const x=s.items.find(r=>r.databaseId===s.sel);
 return'<div class="ms"><div class="pane"><div class="bar"><b style="font-weight:500">Workflow runs</b><span class="sp"></span></div><div class="scr" id="ml">'+(s.items.map(r=>runRow(r,true)).join('')||'<div class="empty">No workflow runs yet.</div>')+'</div></div><div class="pane"><div class="scr" id="md">'+
  (!x?'<div class="empty"><b>Pick a run.</b><br>For a failed run, Freeda can find the first real error and say what to fix.</div>':
  '<div class="dh"><h2>'+esc(x.workflowName)+'</h2><div class="mt"><span class="st '+(x.conclusion==='failure'?'closed':x.conclusion==='success'?'open':'draft')+'">'+esc(x.status!=='completed'?x.status.replace('_',' '):x.conclusion||'done')+'</span><span>'+esc(x.displayTitle)+'</span><span><code>'+esc(x.headBranch)+'</code></span><span>'+esc(x.event)+'</span><span>'+relIso(x.createdAt)+' ago</span></div></div>'
  +'<div class="acts">'+(x.conclusion==='failure'?'<button class="gb" data-a="runlog">'+(s.log?'Hide failed log':'Show failed log')+'</button>'+aiBtn('ci','<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Explain the failure','ci:'+x.databaseId):'')+'<button class="gb" data-a="open" data-u="'+esc(x.url)+'">Open on GitHub</button></div>'+aiBox('ci:'+x.databaseId,'Why it failed')
  +(s.log?'<pre class="gdf big" style="color:#c9cfdf">'+esc(s.log.text||'(no failed-step log)').split('\n').map(l=>'<span>'+(l||' ')+'</span>').join('')+'</pre>':''))+'</div></div></div>'}
function viewLocal(){const L=S.loc.data;if(!L)return'<div class="empty">Loading this project…</div>';
 if(!L.repo)return'<div class="empty"><b>This folder is not a git repository.</b><br>'+esc(S.local?S.local.path:'')+'</div>';
 const st=L.status,c=S.loc.detail,pf=S.pf;if(!pf.base)pf.base=(S.ov&&S.ov.repo&&S.ov.repo.default_branch)||'main';
 const changes=(st.files||[]).slice(0,40).map(f=>'<div class="gf"><span class="gs '+gkLetter(f)+'">'+gkLetter(f)+'</span><span class="gn">'+esc(f.path.split('/').pop())+'</span><span class="gp">'+esc(f.path.includes('/')?f.path.slice(0,f.path.lastIndexOf('/')+1):'')+'</span></div>').join('');
 const cd=c?'<div class="gcd" style="margin:0 12px 8px"><div class="gch"><b>'+c.short+'</b><span>'+esc(c.author)+' · '+gkRel(c.ts)+' ago</span><button class="tb" data-a="closecommit"><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M18 6 6 18"/><path d="m6 6 12 12"/></svg></button></div><div class="gcm">'+esc(c.message)+'</div>'+c.files.slice(0,50).map(f=>'<div class="gf" data-a="cdiff" data-p="'+esc(f.path)+'" data-sha="'+c.sha+'"><span class="gs '+f.status+'">'+f.status+'</span><span class="gn">'+esc(f.path.split('/').pop())+'</span><span class="gp">'+esc(f.path.includes('/')?f.path.slice(0,f.path.lastIndexOf('/')+1):'')+'</span>'+(f.add==null?'':'<span class="fs"><span class="a">+'+f.add+'</span><span class="d">−'+f.del+'</span></span>')+'</div>').join('')+'<div class="gca" style="padding:6px 8px"><button class="gb ai" data-a="explain" data-sha="'+c.sha+'"'+(S.busy['explain']?' disabled':'')+'>'+(S.busy['explain']?'<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Thinking…':'<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Explain this commit')+'</button></div></div>'
  +(S.ai['commit:'+c.sha]?'<div class="aic big" style="margin:0 12px 8px"><div class="aih"><span><svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> About '+c.short+'</span><button data-a="copy" data-k="commit:'+c.sha+'">Copy</button></div><div class="aib">'+gkAIHTML(S.ai['commit:'+c.sha].text)+'</div></div>':'')
  +(S.loc.diff?'<pre class="gdf big" style="margin:0 12px 10px">'+gkDiffHTML(S.loc.diff)+'</pre>':''):'';
 const noUp=!st.upstream;
 return'<div class="loc"><div class="pane"><div class="bar"><b style="font-weight:500">History</b><span class="sp"></span><button class="chip'+(S.loc.filter===''?' on':'')+'" data-a="lfilter" data-v="">All branches</button><button class="chip'+(S.loc.filter==='HEAD'?' on':'')+'" data-a="lfilter" data-v="HEAD">This branch</button></div><div class="scr" id="ml">'+cd+gkGraphHTML(L.commits,gkE,{author:true,maxRefs:3})+'</div></div>'
  +'<div class="pane"><div class="scr"><div class="card"><h3>'+esc(st.detached?'Detached HEAD':st.branch)+(st.ahead?'  <span style="color:#86efac">↑'+st.ahead+'</span>':'')+(st.behind?'  <span style="color:#fcd34d">↓'+st.behind+'</span>':'')+'</h3><div style="font-size:11.5px;color:var(--faint)">'+(st.upstream?'tracking '+esc(st.upstream):'not pushed yet')+(st.changed?' · '+st.changed+' uncommitted':' · clean')+'</div>'+(changes?'<div style="margin-top:6px">'+changes+'</div>':'')+'</div>'
  +'<div class="card"><h3>Open a pull request</h3>'+(!S.slug?'<div class="warn">This project has no GitHub remote, so there is nowhere to open a pull request.</div>':(noUp?'<div class="warn">Push this branch first: <code>git push -u origin '+esc(st.branch)+'</code>. Freeda never pushes for you.</div>':'')
   +'<input class="fi" id="pt" placeholder="Title" value="'+esc(pf.title)+'" spellcheck="false"><textarea id="pb" placeholder="Description" spellcheck="false">'+esc(pf.body)+'</textarea><input class="fi" id="pbase" value="'+esc(pf.base)+'" placeholder="Base branch" spellcheck="false"><label><input type="checkbox" id="pd"'+(pf.draft?' checked':'')+'> Open as draft</label><div class="fr">'+aiBtn('prdraft','<svg width="1em" height="1em" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true" style="vertical-align:-0.125em"><path d="M12 2v6m0 8v6M2 12h6m8 0h6" opacity=".0"/><path d="M12 3l1.8 5.2L19 10l-5.2 1.8L12 17l-1.8-5.2L5 10l5.2-1.8L12 3z"/></svg> Write with Freeda','prdraft')+'<span style="flex:1"></span><button class="gb pri" data-a="createpr">Create pull request</button></div>')+'</div>'
  +'<div class="card"><h3>Branches</h3>'+gkBranchesHTML(L.branches,{max:12})+'</div><div class="card"><h3>Worktrees</h3>'+gkWorktreesHTML({worktrees:L.worktrees})+'</div></div></div></div>'}
/* ---------- render + data ---------- */
function render(){renderHead();const keep={};['ml','md'].forEach(i=>{const e=$(i);if(e)keep[i]=e.scrollTop});const fv=document.activeElement;const ff=fv&&fv.id==='flt'?[fv.selectionStart,fv.selectionEnd]:null;
 $('main').innerHTML=({overview:viewOverview,prs:viewPRs,issues:viewIssues,runs:viewRuns,local:viewLocal})[S.tab]();
 Object.keys(keep).forEach(i=>{const e=$(i);if(e)e.scrollTop=keep[i]});if(ff){const f=$('flt');if(f){f.focus();f.setSelectionRange(ff[0],ff[1])}}
 $('fr').textContent=S.stamp?'updated '+S.stamp:''}
function stamp(){const d=new Date();S.stamp=d.getHours()+':'+String(d.getMinutes()).padStart(2,'0')}
async function load(tab,fresh){if(tab!=='local'&&!hasGH()){render();return}const sl=S.slug;let r;
 if(tab==='overview'){r=await call('overview',sl,!!fresh);if(sl!==S.slug)return;if(r.ok)S.ov=r;else toast(r.error,1)}
 else if(tab==='prs'){r=await call('prs',sl,S.prs.state,!!fresh);if(sl!==S.slug)return;if(r.ok)S.prs.items=r.items;else{S.prs.items=[];toast(r.error,1)}}
 else if(tab==='issues'){r=await call('issues',sl,S.iss.state,!!fresh);if(sl!==S.slug)return;if(r.ok)S.iss.items=r.items;else{S.iss.items=[];toast(r.error,1)}}
 else if(tab==='runs'){r=await call('runs',sl,!!fresh);if(sl!==S.slug)return;if(r.ok)S.runs.items=r.items;else{S.runs.items=[];toast(r.error,1)}}
 else if(tab==='local'){r=await call('local_summary',150,S.loc.filter);if(r.ok)S.loc.data=r;else toast(r.error,1)}
 stamp();render()}
function setTab(t){S.tab=t;render();load(t,false)}
function resetRepo(){S.ov=null;S.prs={state:'open',items:null,q:'',sel:0,d:null,diff:null};S.iss={state:'open',items:null,q:'',sel:0,d:null};S.runs={items:null,sel:0,log:null};S.ai={};S.pf.base=''}
async function pickRepo(slug){S.slug=slug;resetRepo();$('pop').style.display='none';render();load(S.tab==='local'?'overview':S.tab,false);if(S.tab!=='overview')load('overview',false)}
async function selPR(n){S.prs.sel=n;S.prs.d=null;S.prs.diff=null;render();const r=await call('pr',S.slug,n);if(S.prs.sel!==n)return;if(r.ok)S.prs.d=r.pr;else toast(r.error,1);render()}
async function selIssue(n){S.iss.sel=n;S.iss.d=null;render();const r=await call('issue',S.slug,n);if(S.iss.sel!==n)return;if(r.ok)S.iss.d=r.issue;else toast(r.error,1);render()}
async function runAI(kind,key,slug,n){S.busy[key]=1;render();const r=await call('ai',kind,slug,n);delete S.busy[key];if(!r.ok)toast(r.error||'Freeda could not answer that',1);else S.ai[key]={text:r.text,truncated:r.truncated};render()}
async function act(a,el){const d=el.dataset;
 if(a==='selpr')return selPR(+d.n);if(a==='seliss')return selIssue(+d.n);
 if(a==='selrun'){S.runs.sel=+d.n;S.runs.log=null;return render()}
 if(a==='state'){const t=d.k==='prs'?S.prs:S.iss;t.state=d.s;t.items=null;t.sel=0;t.d=null;render();return load(d.k==='prs'?'prs':'issues',true)}
 if(a==='goto'){const t=d.tab,n=+d.n;S.tab=t;render();await load(t,false);if(t==='prs'&&n)selPR(n);if(t==='runs'&&n){S.runs.sel=n;render()}return}
 if(a==='brief')return runAI('repo_brief','brief',S.slug,0);
 if(a==='review')return runAI('pr_review','review:'+S.prs.sel,S.slug,S.prs.sel);
 if(a==='triage')return runAI('issue_triage','triage:'+S.iss.sel,S.slug,S.iss.sel);
 if(a==='ci')return runAI('ci_failure','ci:'+S.runs.sel,S.slug,S.runs.sel);
 if(a==='diff'){if(S.prs.diff){S.prs.diff=null;return render()}const r=await call('pr_diff',S.slug,S.prs.sel);if(!r.ok)return toast(r.error,1);S.prs.diff=r;return render()}
 if(a==='runlog'){if(S.runs.log){S.runs.log=null;return render()}const r=await call('run_log',S.slug,S.runs.sel);if(!r.ok)return toast(r.error,1);S.runs.log=r;return render()}
 if(a==='open'){const r=await call('open_url',d.u);if(!r.ok)toast(r.error,1);return}
 if(a==='openrepo'){const r=await call('open_url','https://github.com/'+S.slug);if(!r.ok)toast(r.error,1);return}
 if(a==='copy'){const t=S.ai[d.k];if(t){copyText(t.text);toast('Copied')}return}
 if(a==='useai'){const t=S.ai[d.k],box=$('cmt');if(t&&box){box.value=t.text;box.focus();toast('Edit it if you like, then press Send')}return}
 if(a==='comment'){const box=$('cmt'),b=box&&box.value.trim();if(!b)return toast('Write something first',1);const kind=d.kind,n=kind==='pr'?S.prs.sel:S.iss.sel;
  const r=await call('post_comment',S.slug,kind,n,b);if(!r.ok)return toast(r.error,1);toast('Posted');if(kind==='pr')selPR(n);else selIssue(n);return}
 if(a==='newissue')return modalIssue();
 if(a==='lfilter'){S.loc.filter=d.v;return load('local')}
 if(a==='closecommit'){S.loc.detail=null;S.loc.diff=null;S.loc.sel='';return render()}
 if(a==='cdiff'){const r=await call('git_diff',d.p,false,d.sha);if(!r.ok)return toast(r.error,1);S.loc.diff=r.text||'(no differences)';return render()}
 if(a==='explain'){const sha=d.sha;S.busy['explain']=1;render();const r=await call('git_ai','explain_commit',sha);delete S.busy['explain'];if(!r.ok)toast(r.error||'Freeda could not answer that',1);else S.ai['commit:'+sha]={text:r.text};return render()}
 if(a==='prdraft'){S.busy['prdraft']=1;syncPF();render();const r=await call('git_ai','pr_description',S.pf.base);delete S.busy['prdraft'];if(!r.ok){toast(r.error||'Freeda could not write that',1);return render()}
  const lines=r.text.trim().split('\n');S.pf.title=lines[0].replace(/^#+\s*|^title:\s*/i,'').replace(/\*\*/g,'').trim().slice(0,120);S.pf.body=lines.slice(1).join('\n').trim();if(r.base)S.pf.base=r.base;return render()}
 if(a==='createpr'){syncPF();if(!S.pf.title.trim())return toast('Give the pull request a title',1);const L=S.loc.data;
  const r=await call('create_pr',S.slug,S.pf.title,S.pf.body,S.pf.base,L.status.branch,S.pf.draft);if(!r.ok)return toast(r.error,1);toast('Pull request created');S.pf={title:'',body:'',base:S.pf.base,draft:false};if(r.url)call('open_url',r.url);load('overview',true);return render()}}
function syncPF(){const t=$('pt');if(t){S.pf.title=t.value;S.pf.body=$('pb').value;S.pf.base=$('pbase').value.trim()||S.pf.base;S.pf.draft=$('pd').checked}}
function copyText(t){try{navigator.clipboard.writeText(t)}catch(e){const a=document.createElement('textarea');a.value=t;document.body.appendChild(a);a.select();document.execCommand('copy');a.remove()}}
function modalIssue(){const m=$('modal'),c=$('mc');c.innerHTML='<h3 style="margin:0 0 10px;font-size:14px;font-weight:500;color:var(--text)">New issue in '+esc(S.slug)+'</h3><input class="fi" id="nt" placeholder="Title" spellcheck="false"><textarea id="nb" placeholder="What is going on?" spellcheck="false"></textarea><input class="fi" id="nl" placeholder="Labels, comma separated (optional)" spellcheck="false"><div class="fr"><span style="flex:1"></span><button class="gb" id="nc">Cancel</button><button class="gb pri" id="ns">Create issue</button></div>';
 m.style.display='flex';$('nt').focus();$('nc').onclick=()=>m.style.display='none';
 $('ns').onclick=async()=>{const t=$('nt').value.trim();if(!t)return toast('Give the issue a title',1);const labels=$('nl').value.split(',').map(x=>x.trim()).filter(Boolean);
  const r=await call('create_issue',S.slug,t,$('nb').value,labels);if(!r.ok)return toast(r.error,1);m.style.display='none';toast('Issue created');S.iss.items=null;load('issues',true);load('overview',true)}}
/* ---------- events ---------- */
$('main').addEventListener('click',e=>{const el=e.target.closest('[data-a]');if(el){act(el.dataset.a,el);return}
 const gk=e.target.closest('.gkr');if(gk&&S.tab==='local'){(async()=>{const r=await call('git_show',gk.dataset.sha);if(!r.ok)return toast(r.error,1);S.loc.detail=r;S.loc.sel=gk.dataset.sha;S.loc.diff=null;render()})();return}
 const bi=e.target.closest('.gbi');if(bi&&S.tab==='local'){(async()=>{if(bi.classList.contains('cur'))return;const r=await call('git_switch',bi.dataset.b,false);if(!r.ok)return toast(r.error,1);toast('Switched to '+r.branch);load('local')})();return}
 const wt=e.target.closest('.gwt');if(wt&&S.tab==='local'&&!wt.classList.contains('cur')){(async()=>{const r=await call('set_root',wt.dataset.path);if(!r.ok)return toast(r.error,1);S.local=r.local;S.loc={data:null,sel:'',detail:null,diff:null,filter:S.loc.filter};if(r.local.slug&&r.local.slug!==S.slug){S.slug=r.local.slug;resetRepo()}render();load('local')})()}});
$('main').addEventListener('input',e=>{if(e.target.id==='flt'){const t=S.tab==='prs'?S.prs:S.iss;t.q=e.target.value;render()}});
$('tabs').addEventListener('click',e=>{const b=e.target.closest('[data-t]');if(b)setTab(b.dataset.t)});
$('rf').onclick=async()=>{const b=$('rf');b.classList.add('spin');await load(S.tab,true);b.classList.remove('spin')};
$('mn').onclick=()=>call('minimize');$('cl').onclick=()=>call('close');
function popRender(){const q=$('pq').value.toLowerCase(),L=S.local,items=[];
 if(L)items.push({slug:L.slug||'',name:L.name+' (this project)',sub:L.branch?'⎇ '+L.branch:'',local:1});
 S.repos.forEach(r=>{if(!(L&&r.slug===L.slug))items.push({slug:r.slug,name:r.slug,sub:(r.private?'private':'public')+(r.language?' · '+r.language:'')})});
 const f=items.filter(i=>!q||(i.name+i.slug).toLowerCase().includes(q));
 $('pl').innerHTML=f.map((i,k)=>'<div class="pi'+(i.slug===S.slug&&S.slug?' on':'')+'" data-s="'+esc(i.slug)+'" data-l="'+(i.local?1:0)+'"><b>'+esc(i.name)+'</b><small>'+esc(i.sub)+'</small></div>').join('')||'<div class="empty">No matches.</div>'}
$('rp').onclick=()=>{const p=$('pop');if(p.style.display==='flex'){p.style.display='none';return}p.style.display='flex';$('pq').value='';popRender();$('pq').focus()};
$('pq').addEventListener('input',popRender);
$('pl').addEventListener('click',e=>{const i=e.target.closest('.pi');if(!i)return;if(i.dataset.s)pickRepo(i.dataset.s);else{$('pop').style.display='none';setTab('local')}});
document.addEventListener('mousedown',e=>{if(!e.target.closest('#pop')&&!e.target.closest('#rp'))$('pop').style.display='none'});
document.addEventListener('keydown',e=>{const tag=(e.target.tagName||'').toLowerCase(),typing=tag==='input'||tag==='textarea';
 if(e.key==='Escape'){$('pop').style.display='none';$('modal').style.display='none';return}
 if(typing||e.metaKey||e.ctrlKey||e.altKey)return;
 if(e.key>='1'&&e.key<='5'){setTab(TABS[+e.key-1][0]);return}
 if(e.key==='r'||e.key==='R'){$('rf').click();return}
 if(e.key==='/'){const f=$('flt');if(f){e.preventDefault();f.focus()}return}
 if(e.key==='ArrowDown'||e.key==='ArrowUp'){const dir=e.key==='ArrowDown'?1:-1;
  if(S.tab==='prs'&&S.prs.items){const l=fq(S.prs.items,S.prs.q,['title','author','headRefName','number']),i=l.findIndex(p=>p.number===S.prs.sel),n=l[Math.max(0,Math.min(l.length-1,(i<0?(dir>0?0:l.length-1):i+dir)))];if(n){e.preventDefault();selPR(n.number)}}
  else if(S.tab==='issues'&&S.iss.items){const l=fq(S.iss.items,S.iss.q,['title','author','number']),i=l.findIndex(p=>p.number===S.iss.sel),n=l[Math.max(0,Math.min(l.length-1,(i<0?(dir>0?0:l.length-1):i+dir)))];if(n){e.preventDefault();selIssue(n.number)}}
  else if(S.tab==='runs'&&S.runs.items){const l=S.runs.items,i=l.findIndex(p=>p.databaseId===S.runs.sel),n=l[Math.max(0,Math.min(l.length-1,(i<0?(dir>0?0:l.length-1):i+dir)))];if(n){e.preventDefault();S.runs.sel=n.databaseId;S.runs.log=null;render()}}}});
/* ---------- boot ---------- */
async function start(){renderHead();$('main').innerHTML='<div class="empty">Starting…</div>';
 const r=await call('boot');if(!r.ok){$('main').innerHTML='<div class="empty"><b>Could not start.</b><br>'+esc(r.error||'')+'</div>';return}
 S.gh=r.gh;S.local=r.local;S.slug=r.local.slug||'';
 if(S.gh.authed){call('repos').then(x=>{if(x.ok){S.repos=x.items;if(!S.slug&&x.items.length){S.slug=x.items[0].slug;renderHead();load(S.tab)}}})}
 renderHead();if(!S.slug&&!hasGH())S.tab='local';render();load(S.tab);
 setInterval(()=>{if(!document.hidden&&document.hasFocus()&&!['INPUT','TEXTAREA'].includes((document.activeElement||{}).tagName||''))load(S.tab,false)},60000)}
window.addEventListener('pywebviewready',start);setTimeout(()=>{if(!window.pywebview)start()},500);
</script></body></html>
"""

PAGE = (_PAGE_TEMPLATE
        .replace("/*GITKIT_CSS*/", gitkit.GRAPH_CSS + gitkit.PANEL_CSS)
        .replace("/*GITKIT_JS*/", gitkit.GRAPH_JS + gitkit.PANEL_JS))


def main() -> None:
    api = Api()
    window = webview.create_window(
        "Freeda GitHub",
        html=PAGE,
        width=1380,
        height=860,
        min_size=(980, 600),
        frameless=True,
        easy_drag=False,
        transparent=True,
        resizable=True,
        js_api=api,
    )
    api.win = window
    try:
        webview.start(debug=False)
    except KeyboardInterrupt:
        sys.exit(0)


if __name__ == "__main__":
    main()
