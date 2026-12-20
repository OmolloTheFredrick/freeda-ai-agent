"""WorkspaceApi career-widget surface methods.

Extracted from ``wsapi_home`` so the Home/inbox leaf stays within the
repository file-length budget. Behaviour is unchanged; ``workspace.py`` delegates
these methods through ``_leaf_career``.
"""
from __future__ import annotations

import json
import threading
import time
import traceback
from typing import Any, Optional


def _facade():
    import sys
    mod = sys.modules.get("freeda_app.surfaces.workspace") or sys.modules.get("workspace")
    if mod is not None:
        return mod
    return __import__("freeda_app.surfaces.workspace", fromlist=["x"])


def career_shortlist(self, jid: str = "") -> dict[str, Any]:
    """Move a job to the shortlist (owner only); the widget calls this."""
    return self._career_action("shortlist", jid)


def career_dismiss(self, jid: str = "") -> dict[str, Any]:
    """Dismiss a job so it never comes back (owner only)."""
    return self._career_action("dismiss", jid)


def career_add_link(self, url: str = "") -> dict[str, Any]:
    """Fetch, score and add one pasted job link (owner only); the widget calls this."""
    return self._career_action("add_link", "", {"url": url})


def career_role_detail(self, jid: str = "") -> dict[str, Any]:
    """Deterministic data for the role modal's About tab (owner only).

    No model call and no browser. Generated insights (salary estimate, a day
    in the role, gaps, learning) arrive in a later slice behind a Generate
    button; this method returns only what the store and the draft check hold.
    """
    try:
        from freeda_core import career
        from freeda_core.career import store, tailor
    except Exception as exc:  # noqa: BLE001 - never break the widget
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if not career.enabled():
        return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
    job = store.get(str(jid or ""))
    if job is None:
        return {"ok": False, "error": f"No job {jid!r}"}
    check = tailor.read_check(job.get("id")) or {}
    files: list[dict[str, Any]] = []
    folder = tailor.application_dir(str(job.get("id") or ""))
    for name in ("cv.md", "cover.md", "answers.json", "job.json"):
        path = folder / name
        if path.is_file():
            files.append({"name": name, "chars": path.stat().st_size})
    drafts: dict[str, str] = {}
    for name in ("cv.md", "cover.md"):
        path = folder / name
        if path.is_file():
            try:
                drafts[name] = path.read_text(encoding="utf-8")
            except OSError:
                pass
    state = str(job.get("state") or "new")
    reasons = [str(reason) for reason in (job.get("reasons") or []) if str(reason).strip()]
    flagged = [str(item) for item in (check.get("flagged") or []) if str(item).strip()]
    try:
        from freeda_core.career import insights as career_insights
        cached = career_insights.read(str(job.get("id") or ""))
    except Exception:  # noqa: BLE001 - the About tab must render without it
        cached = None
    form = None
    try:
        form_path = folder / "form.json"
        if form_path.is_file():
            form = json.loads(form_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        form = None
    return {
        "ok": True,
        "id": job.get("id"),
        "title": job.get("title") or "(no title)",
        "company": job.get("company") or "",
        "location": job.get("location") or "",
        "url": job.get("canonical_url") or job.get("url") or "",
        "score": job.get("score"),
        "state": state,
        "source": job.get("source") or "",
        "posted_at": job.get("posted_at") or "",
        "reasons": reasons,      # the match details / pros
        "gaps": [],              # not stored; generated insights fill this later
        "cons": [],              # not stored; generated insights fill this later
        "check": {"ok": bool(check.get("ok")), "flagged": flagged},
        "tailored": state in ("tailored", "applied") and bool(check.get("ok")),
        "files": files,
        "drafts": drafts,
        "insights": cached,
        "insights_error": "",
        "form": form,
        "form_error": "",
    }


def career_save_drafts(self, jid: str = "", cv: str = "", cover: str = "") -> dict[str, Any]:
    """Save edited job-local drafts and re-run the fact check (owner only).

    Never touches the master CV. Returns the refreshed role detail so the
    open modal can re-render; a failing check makes the job ``shortlisted``
    again, so Apply is refused until it passes.
    """
    try:
        from freeda_core import career
        from freeda_core.career import store, tailor
    except Exception as exc:  # noqa: BLE001 - never break the widget
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if not career.enabled():
        return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
    if store.get(str(jid or "")) is None:
        return {"ok": False, "error": f"No job {jid!r}"}
    try:
        if str(cv or "").strip():
            tailor.write_draft(jid, "cv.md", cv)
        if str(cover or "").strip():
            tailor.write_draft(jid, "cover.md", cover)
        result = tailor.recheck(jid)
    except (ValueError, KeyError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    detail = self.career_role_detail(jid)
    if isinstance(detail, dict) and detail.get("ok"):
        detail["check"] = {"ok": bool(result["ok"]), "flagged": result["flagged"]}
        detail["tailored"] = bool(result["ok"])
    return detail


def career_generate_insights(self, jid: str = "") -> dict[str, Any]:
    """Generate and cache role insights on demand (owner only, one click).

    Returns the full role detail (so the open modal can re-render) with
    ``insights`` set, or ``insights_error`` when generation fails. Nothing is
    generated unless this method is called; the cache is reused on open.
    """
    try:
        from freeda_core import career
        from freeda_core.career import insights as career_insights
        from freeda_core.career import profile as prof, store
    except Exception as exc:  # noqa: BLE001 - never break the widget
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if not career.enabled():
        return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
    job = store.get(str(jid or ""))
    if job is None:
        return {"ok": False, "error": f"No job {jid!r}"}
    result = career_insights.generate(job, prof.read_cv())
    detail = self.career_role_detail(jid)
    if not isinstance(detail, dict) or not detail.get("ok"):
        return detail if isinstance(detail, dict) else {"ok": False, "error": "detail failed"}
    if result.get("valid"):
        career_insights.write(jid, result)
        detail["insights"] = result
    else:
        detail["insights_error"] = str(result.get("error") or "generation failed")
    return detail


def career_preview_form(self, jid: str = "", refresh: bool = False) -> dict[str, Any]:
    """Snapshot the application form headlessly (cached) and return the detail.

    No window opens and nothing is submitted; values are planned from the
    profile and the tailored files. Owner only.
    """
    try:
        from freeda_core import career
        from freeda_core.career import store
        from freeda_app.integrations import career_browser
    except Exception as exc:  # noqa: BLE001 - never break the widget
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if not career.enabled():
        return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
    if store.get(str(jid or "")) is None:
        return {"ok": False, "error": f"No job {jid!r}"}
    result = career_browser.preview(str(jid), refresh=bool(refresh))
    detail = self.career_role_detail(jid)
    if isinstance(detail, dict) and detail.get("ok"):
        detail["form"] = result if result.get("ok") else None
        detail["form_error"] = ("" if result.get("ok")
                                else str(result.get("error") or "preview failed"))
    return detail


def career_apply_start(self, jid: str = "", overrides: Any = None) -> dict[str, Any]:
    """Start the existing two-card apply flow for one tailored job (owner only).

    Runs in a background thread so the bridge call returns at once; the
    approval cards reach this workspace window through the broker, and the
    outcome is written to ``fill.json``. Requires ``FREEDA_CAREER_APPLY``.
    """
    import threading

    try:
        from freeda_core import career
        from freeda_core.career import store, tailor
        from freeda_app.integrations import career_browser
    except Exception as exc:  # noqa: BLE001 - never break the widget
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if not career.enabled():
        return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
    if not career_browser.enabled():
        return {"ok": False, "error": "career apply is disabled (FREEDA_CAREER_APPLY=0)"}
    job = store.get(str(jid or ""))
    if job is None:
        return {"ok": False, "error": f"No job {jid!r}"}
    if str(job.get("state")) not in ("tailored", "applied"):
        return {"ok": False, "error": "tailor the job and pass the check first"}
    if not tailor.passed(str(jid)):
        return {"ok": False, "error": "the draft has not passed the fact check"}
    chosen: dict[str, str] = {}
    if isinstance(overrides, dict):
        chosen = {str(key): str(value) for key, value in overrides.items()
                  if str(value).strip()}
    elif isinstance(overrides, str) and overrides.strip():
        try:
            parsed = json.loads(overrides)
            if isinstance(parsed, dict):
                chosen = {str(key): str(value) for key, value in parsed.items()
                          if str(value).strip()}
        except (ValueError, TypeError):
            chosen = {}
    running = _facade().WorkspaceApi._APPLY_THREADS.get(str(jid))
    if running is not None and running.is_alive():
        return {"ok": True, "status": "running"}

    def _run() -> None:
        try:
            career_browser.start(str(jid), overrides=chosen)
        except Exception:  # noqa: BLE001 - the outcome lands in fill.json
            pass

    thread = threading.Thread(target=_run, daemon=True,
                              name=f"career-apply-{str(jid)[:8]}")
    _facade().WorkspaceApi._APPLY_THREADS[str(jid)] = thread
    thread.start()
    return {"ok": True, "status": "started"}


def _career_action(action: str, jid: str,
                   extra: Optional[dict[str, Any]] = None) -> dict[str, Any]:
    try:
        from freeda_core import career
        from freeda_core.career import store
    except Exception as exc:  # noqa: BLE001 - never break the widget
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    if not career.enabled():
        return {"ok": False, "error": "the career agent is off (FREEDA_CAREER=0)"}
    try:
        if action == "add_link":
            import asyncio

            from freeda_core.career import link
            row = asyncio.run(link.add(str((extra or {}).get("url") or "")))
            return {"ok": bool(row), "job": row}
        if action == "shortlist":
            ok = store.set_state(str(jid or ""), "shortlisted")
        else:
            ok = store.dismiss(str(jid or ""))
    except PermissionError as exc:
        return {"ok": False, "error": str(exc)}
    except (ValueError, KeyError, RuntimeError, OSError) as exc:
        return {"ok": False, "error": str(exc)}
    return {"ok": bool(ok)}


