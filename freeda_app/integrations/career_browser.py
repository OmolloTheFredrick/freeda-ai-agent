"""The narrow Playwright wrapper and the two-card apply flow (CA5).

Two rules shape this module:

- **Narrow actions only.** The wrapper can `goto`, `snapshot_fields`,
  `snapshot_buttons`, `fill`, `upload`, `check`, `screenshot` and `submit`. There
  is **no `evaluate`**, no arbitrary selector taken from the model, and no
  navigation outside the posting's own domain or an allowlisted ATS domain
  (`domain_allowed`). The field ids the model sees come from a snapshot the
  wrapper took itself, never from the model.
- **Two approval cards, fail closed.** `start()` opens the browser only after
  card #1 is approved, and clicks submit only after card #2. A denied card, a
  missing UI, or a non-owner stops with the job state unchanged. Typed chat text
  is never an approval (root ``AGENTS.md`` §7).

The values typed into a form come only from approved sources: ``profile.json``
contact fields, the tailored ``applications/<job_id>/{cv,cover}.md``, answers the
owner typed into card #1, and answers Freeda drafts from ``cv.md`` for the
form's own free-text questions (``answers.py``, reorder/rephrase only, each one
fact-checked). Anything else — eligibility, salary, visa, demographic or legal
questions — is left blank for the owner, never guessed (owner decision D5,
plan §7).

Playwright is imported lazily inside :meth:`CareerBrowser.open`, so importing
this module (and the tests) needs no browser.
"""
from __future__ import annotations

import json
import os
import tempfile
import threading
import time
from pathlib import Path
from typing import Any, Callable, Optional
from urllib.parse import urlsplit

from freeda_app.runtime import approvals
from freeda_core import career, paths
from freeda_core.career import answers as career_answers, profile as prof, store, tailor

FLAG = "FREEDA_CAREER_APPLY"

#: ATS domains the browser may navigate to and fill on (plan §7).
ATS_ALLOWLIST = ("greenhouse.io", "lever.co", "workable.com", "ashbyhq.com",
                 "smartrecruiters.com", "myworkdayjobs.com")
#: Sites whose automated apply is refused (their terms forbid it): the owner is
#: shown the page and finishes by hand (owner decision D5).
EXCLUDED_DOMAINS = ("linkedin.com", "indeed.com")

SCREENSHOT_NAME = "apply-before-submit.png"
MAX_SHOWN = 60

#: Live browser sessions left open for the owner, keyed by job id.
_SESSIONS: dict[str, Any] = {}
_LOCK = threading.RLock()


def enabled(env: Optional[dict[str, str]] = None) -> bool:
    """Whether apply (and Playwright) is switched on (``FREEDA_CAREER_APPLY``)."""
    value = str((env if env is not None else os.environ).get(FLAG, "0")).strip().lower()
    return value not in ("", "0", "false", "no", "off")


def profile_dir() -> Path:
    return career.root() / "browser-profile"


# ------------------------------------------------------------------- allowlist
def _host(url: str) -> str:
    netloc = urlsplit(str(url or "")).netloc.lower()
    if "@" in netloc:
        netloc = netloc.rsplit("@", 1)[-1]
    if ":" in netloc:
        netloc = netloc.split(":", 1)[0]
    return netloc[4:] if netloc.startswith("www.") else netloc


def _under(host: str, domain: str) -> bool:
    return bool(host) and (host == domain or host.endswith("." + domain))


def is_ats(url: str) -> bool:
    host = _host(url)
    return any(_under(host, domain) for domain in ATS_ALLOWLIST)


def is_excluded(url: str) -> bool:
    """LinkedIn / Indeed Easy Apply: open for the owner, never automate (D5)."""
    host = _host(url)
    return any(_under(host, domain) for domain in EXCLUDED_DOMAINS)


def domain_allowed(url: str, posting_url: str = "") -> bool:
    """Only the posting's own domain or an allowlisted ATS domain may be opened."""
    parts = urlsplit(str(url or ""))
    if parts.scheme not in ("http", "https"):
        return False
    host = _host(url)
    if not host:
        return False
    if is_ats(url):
        return True
    posting_host = _host(posting_url)
    if posting_host and (host == posting_host or host.endswith("." + posting_host)
                         or posting_host.endswith("." + host)):
        return True
    return False


# --------------------------------------------------------------- the wrapper
class CareerBrowser:
    """A thin wrapper over one Playwright page. No ``evaluate``; narrow actions only.

    The real browser is headed and persistent, in ``career/browser-profile``, so
    the owner logs into the sites by hand once (owner decision D4). Playwright is
    imported in :meth:`open`.
    """

    def __init__(self, posting_url: str = "", *,
                 user_data_dir: Optional[Path] = None, headless: bool = False) -> None:
        self.posting_url = str(posting_url or "")
        self.user_data_dir = Path(user_data_dir) if user_data_dir else profile_dir()
        self.headless = bool(headless)
        self._pw: Any = None
        self._context: Any = None
        self._page: Any = None
        self._fields: dict[str, dict[str, Any]] = {}
        self._buttons: dict[str, dict[str, Any]] = {}

    # -- lifecycle ---------------------------------------------------------
    def open(self) -> "CareerBrowser":
        from playwright.sync_api import sync_playwright  # lazy: tests import this module without Playwright

        paths.ensure_private_dir(self.user_data_dir)
        self._pw = sync_playwright().start()
        self._context = self._pw.chromium.launch_persistent_context(
            user_data_dir=str(self.user_data_dir), headless=self.headless)
        pages = getattr(self._context, "pages", [])
        self._page = pages[0] if pages else self._context.new_page()
        return self

    def close(self) -> None:
        for closer in (getattr(self._context, "close", None), getattr(self._pw, "stop", None)):
            try:
                if closer:
                    closer()
            except Exception:  # noqa: BLE001 - closing must never raise
                pass
        self._context = self._page = self._pw = None

    # -- navigation --------------------------------------------------------
    def goto(self, url: str) -> str:
        """Open ``url`` only on the posting's domain or an allowlisted ATS."""
        if not domain_allowed(url, self.posting_url):
            raise PermissionError(
                f"refused: {_host(url) or url!r} is not the posting's domain "
                f"or an allowlisted ATS")
        self._page.goto(url, wait_until="domcontentloaded", timeout=30_000)
        return self._page.url

    # -- the DOM, read as data --------------------------------------------
    def snapshot_fields(self) -> list[dict[str, Any]]:
        """Every input/textarea/select as ``{id,label,type,required}`` (no values)."""
        self._fields = {}
        out: list[dict[str, Any]] = []
        labels = self._label_map()
        locator = self._page.locator("input, textarea, select")
        for index in range(locator.count()):
            element = locator.nth(index)
            entry = _field_entry(element, index, labels)
            self._fields[entry["id"]] = {"locator": element, **entry}
            out.append({key: entry[key] for key in ("id", "label", "type", "required")})
        return out

    def _label_map(self) -> dict[str, str]:
        """The page's ``<label for="…">`` texts, so a snapshot names a question.

        Playwright's ``fill`` reads a label only from ``aria-label``/``placeholder``;
        a required question often carries its text in a plain ``<label for>``.
        """
        out: dict[str, str] = {}
        try:
            locator = self._page.locator("label[for]")
            for index in range(locator.count()):
                element = locator.nth(index)
                target = str(element.get_attribute("for") or "").strip()
                if not target or target in out:
                    continue
                text = " ".join(str(element.inner_text() or "").split())
                if text:
                    out[target] = text
        except Exception:  # noqa: BLE001 - a label is a nicety, never a failure
            return out
        return out

    def snapshot_buttons(self) -> list[dict[str, Any]]:
        """Every button / submit input as ``{id,label}``."""
        self._buttons = {}
        out: list[dict[str, Any]] = []
        locator = self._page.locator("button, input[type=submit], a[role=button]")
        for index in range(locator.count()):
            element = locator.nth(index)
            entry = _button_entry(element, index)
            self._buttons[entry["id"]] = {"locator": element, **entry}
            out.append({key: entry[key] for key in ("id", "label")})
        return out

    # -- narrow actions ----------------------------------------------------
    def fill(self, field_id: str, value: str) -> None:
        entry = self._fields.get(str(field_id))
        if entry is None:
            raise KeyError(f"no field {field_id!r} in the last snapshot")
        entry["locator"].fill(str(value))

    def upload(self, field_id: str, file: str) -> None:
        entry = self._fields.get(str(field_id))
        if entry is None:
            raise KeyError(f"no field {field_id!r} in the last snapshot")
        entry["locator"].set_input_files(str(file))

    def check(self, field_id: str) -> None:
        entry = self._fields.get(str(field_id))
        if entry is None:
            raise KeyError(f"no field {field_id!r} in the last snapshot")
        entry["locator"].check()

    def screenshot(self, path: Path) -> str:
        self._page.screenshot(path=str(path), full_page=True)
        return str(path)

    def submit(self, button_id: str) -> None:
        entry = self._buttons.get(str(button_id))
        if entry is None:
            raise KeyError(f"no button {button_id!r} in the last snapshot")
        entry["locator"].click()


def _field_entry(element: Any, index: int,
                 labels: Optional[dict[str, str]] = None) -> dict[str, Any]:
    def attr(name: str) -> str:
        try:
            return str(element.get_attribute(name) or "")
        except Exception:  # noqa: BLE001 - a missing attribute is empty
            return ""

    name, element_id = attr("name"), attr("id")
    etype = attr("type").lower() or "text"
    # A custom (React) select exposes itself as role=combobox / aria-haspopup, but
    # its tag is still <input type=text>. The narrow wrapper has no keypress action,
    # so it can set text but cannot pick an option; mark it so nothing guesses.
    if attr("role").lower() == "combobox" or attr("aria-haspopup").strip():
        etype = "combobox"
    # The visible <label for="…"> is the question; prefer it over an id-like name.
    visible = str((labels or {}).get(element_id) or "").strip()
    label = (visible or attr("aria-label").strip() or attr("placeholder").strip()
             or name or element_id or f"field-{index}")
    return {"id": name or element_id or f"field-{index}", "label": label,
            "type": etype, "required": element.get_attribute("required") is not None}


def _button_entry(element: Any, index: int) -> dict[str, Any]:
    def attr(name: str) -> str:
        try:
            return str(element.get_attribute(name) or "")
        except Exception:  # noqa: BLE001
            return ""

    label = ""
    try:
        label = str(element.inner_text() or "").strip()
    except Exception:  # noqa: BLE001 - an input has no text
        label = ""
    label = label or attr("value") or attr("aria-label") or attr("name") or "submit"
    return {"id": attr("id") or attr("name") or f"button-{index}", "label": label}


# ---------------------------------------------------- values and field plan
def _first(value: Any) -> str:
    parts = str(value or "").split()
    return parts[0] if parts else ""


def _last(value: Any) -> str:
    parts = str(value or "").split()
    return parts[-1] if parts else ""


#: Social profiles that are not a personal "website" when a form also offers one.
SOCIAL_LINKS = ("linkedin", "github", "twitter", "facebook", "instagram")


def _first_link(values: dict[str, Any], needle: str = "",
                exclude: tuple[str, ...] = ()) -> str:
    """The first approved link containing ``needle`` and none of ``exclude``."""
    links = values.get("links") or []
    if isinstance(links, str):
        links = [part.strip() for part in links.split(",")]
    for link in links:
        text = str(link or "").strip()
        low = text.lower()
        if not text:
            continue
        if needle and needle not in low:
            continue
        if any(bad in low for bad in exclude):
            continue
        return text
    return ""


def _country(location: Any) -> str:
    """The country part of a "City, Country" location (or the whole string)."""
    text = str(location or "").strip()
    if not text:
        return ""
    parts = [part.strip() for part in text.split(",") if part.strip()]
    return parts[-1] if parts else ""


def _match_value(label: str, field_id: str, ftype: str,
                 values: dict[str, Any]) -> Optional[tuple[str, str]]:
    """The single approved value a field matches, or ``None`` (leave blank)."""
    hay = f"{label} {field_id}".strip().lower().replace("_", " ").replace("-", " ").replace(".", " ")

    def pick(kind: str, value: Any) -> Optional[tuple[str, str]]:
        text = str(value or "").strip()
        return (kind, text) if text else None

    if ftype == "email" or "email" in hay or "e-mail" in hay:
        return pick("email", values.get("email"))
    if ftype == "tel" or any(w in hay for w in ("phone", "mobile", "telephone")):
        return pick("phone", values.get("phone"))
    if "linkedin" in hay:
        return pick("linkedin", _first_link(values, "linkedin"))
    if "github" in hay:
        return pick("link", _first_link(values, "github"))
    if any(w in hay for w in ("website", "portfolio", "homepage", "personal site", " url", "url")):
        return pick("link", _first_link(values, exclude=SOCIAL_LINKS))
    if "first name" in hay or "given name" in hay or "forename" in hay:
        return pick("first_name", _first(values.get("name")))
    if ("last name" in hay or "family name" in hay or "surname" in hay):
        return pick("last_name", _last(values.get("name")))
    if "full name" in hay or hay == "name" or "your name" in hay:
        return pick("name", values.get("name"))
    label_low = " ".join(str(label or "").lower().split())
    if (field_id.lower() in ("country", "nationality")
            or label_low in ("country", "country of residence", "country of citizenship",
                             "nationality", "your country")):
        return pick("country", _country(values.get("location")))
    if any(w in hay for w in ("location", "city", "address", "where are you based")):
        return pick("location", values.get("location"))
    if field_id in values:
        return pick(field_id, values.get(field_id))
    return None


def _match_file(label: str, field_id: str, files: dict[str, str]) -> Optional[tuple[str, str]]:
    hay = f"{label} {field_id}".lower().replace("_", " ").replace("-", " ").replace(".", " ")
    if "cover" in hay and files.get("cover"):
        return ("cover", files["cover"])
    if any(w in hay for w in ("resume", "curriculum", " cv", "cv ", "cv_", "upload cv")) \
            and files.get("cv"):
        return ("cv", files["cv"])
    if (label.strip().lower() in ("cv", "resume")) and files.get("cv"):
        return ("cv", files["cv"])
    return None


def plan_fill(fields: list[dict[str, Any]], values: dict[str, Any],
              files: Optional[dict[str, str]] = None) -> dict[str, list[dict[str, Any]]]:
    """Decide, field by field, what to type and what to leave blank.

    Nothing is guessed: a field with no approved value is skipped, and a required
    one is listed under ``blank`` so the owner sees it on the review card. Password
    inputs are never filled.
    """
    files = files or {}
    fill: list[dict[str, Any]] = []
    check: list[dict[str, Any]] = []
    blank: list[dict[str, Any]] = []
    skip: list[dict[str, Any]] = []
    for field in fields:
        field_id = str(field.get("id") or "")
        ftype = str(field.get("type") or "").lower()
        label = str(field.get("label") or field_id)
        if ftype == "file":
            matched = _match_file(label, field_id, files)
            if matched:
                fill.append({"field_id": field_id, "label": label, "kind": matched[0],
                             "value": matched[1]})
            else:
                skip.append({"field_id": field_id, "label": label, "reason": "no document matched"})
            continue
        if ftype in ("combobox", "select", "select-one"):
            skip.append({"field_id": field_id, "label": label,
                         "reason": "a dropdown the owner picks by hand"})
            continue
        if ftype in ("hidden", "submit", "button", "image", "reset"):
            skip.append({"field_id": field_id, "label": label, "reason": f"{ftype} input"})
            continue
        if ftype == "password":
            skip.append({"field_id": field_id, "label": label, "reason": "passwords are never filled"})
            continue
        matched = _match_value(label, field_id, ftype, values)
        if matched is None:
            if field.get("required"):
                blank.append({"field_id": field_id, "label": label, "required": True})
            else:
                skip.append({"field_id": field_id, "label": label, "reason": "no approved value"})
            continue
        row = {"field_id": field_id, "label": label, "kind": matched[0], "value": matched[1]}
        if ftype in ("checkbox", "radio"):
            check.append(row)
        else:
            fill.append(row)
    return {"fill": fill, "check": check, "blank": blank, "skip": skip}


#: Field types an owner override may set (never files or a dropdown's hidden state).
_OVERRIDE_TYPES = ("text", "email", "tel", "url", "number", "textarea", "search")


def _apply_overrides(plan: dict[str, list[dict[str, Any]]],
                     fields: list[dict[str, Any]],
                     overrides: Optional[dict[str, Any]]) -> dict[str, list[dict[str, Any]]]:
    """Let owner-typed values replace the plan for the fields they name.

    Used by the form preview: whatever the owner edits is what gets typed. An
    unknown field, an empty value, a file or a dropdown is ignored.
    """
    if not overrides:
        return plan
    meta = {str(f.get("id") or ""): f for f in fields}
    merged = {key: list(rows) for key, rows in plan.items()}
    for raw_id, raw_value in overrides.items():
        field_id = str(raw_id or "")
        text = str(raw_value or "").strip()
        field = meta.get(field_id)
        if not text or field is None:
            continue
        ftype = str(field.get("type") or "").lower()
        if ftype and ftype not in _OVERRIDE_TYPES:
            continue
        for bucket in ("fill", "blank", "skip"):
            merged[bucket] = [row for row in merged.get(bucket, [])
                              if row.get("field_id") != field_id]
        merged.setdefault("fill", []).append(
            {"field_id": field_id, "label": str(field.get("label") or field_id),
             "kind": "override", "value": text})
    return merged


def _pick_submit(buttons: list[dict[str, Any]]) -> str:
    for word in ("submit", "apply", "send"):
        for button in buttons:
            if word in str(button.get("label") or "").lower():
                return str(button.get("id") or "")
    return ""


# ------------------------------------------------------------- the apply flow
def _default_ask(request: approvals.ApprovalRequest) -> approvals.ApprovalDecision:
    """The default: block this thread on the process-wide approval broker."""
    return approvals.BROKER.request(request, timeout=300.0)


def _default_notify(notice: dict[str, Any]) -> None:
    try:
        from freeda_app.shared import recent_notices

        recent_notices.emit([notice])
    except Exception:  # noqa: BLE001 - a notice must not fail the apply
        pass


def _open_default(url: str) -> "CareerBrowser":
    return CareerBrowser(url)


def _card1_fields(contact: dict[str, Any]) -> list[dict[str, Any]]:
    """The owner may type/override the contact values on the first card."""
    return [
        {"key": "name", "title": "Full name", "type": "string"},
        {"key": "email", "title": "Email", "type": "string"},
        {"key": "phone", "title": "Phone", "type": "string"},
        {"key": "location", "title": "Location", "type": "string"},
        {"key": "links", "title": "Links (comma separated)", "type": "string"},
    ]


def _show(value: Any) -> str:
    text = str(value or "")
    return text if len(text) <= MAX_SHOWN else text[:MAX_SHOWN] + "…"


def _card2(job: dict[str, Any], plan: dict[str, list[dict[str, Any]]],
           shot: Optional[str]) -> approvals.ApprovalRequest:
    lines = [f"{row['label']}: {_show(row.get('value'))}"
             for row in plan["fill"] + plan["check"]]
    lines += [f"{row['label']}: (left blank)" for row in plan["blank"]]
    code = "\n".join(lines) or "(nothing in the form matched an approved value)"
    meta = [{"label": "job", "value": str(job.get("id") or "")},
            {"label": "company", "value": str(job.get("company") or "")}]
    if shot:
        meta.append({"label": "screenshot", "value": str(shot)})
    drafted = any(row.get("kind") == "answer" for row in plan.get("fill", []))
    return approvals.ApprovalRequest(
        title="Review before submitting",
        message=(f"{job.get('title') or '(no title)'} at {job.get('company') or '?'}. "
                 + ("Free-text answers are drafted from your CV. " if drafted else "")
                 + "Submit, or leave the tab open to change anything by hand."),
        code=code[:2000],
        kind="career_submit",
        question="Submit this application?",
        approve_label="Submit application",
        deny_label="Don't submit",
        options=[{"id": "leave", "label": "Leave open for me"}],
        meta=meta,
    )


def _document_files(job_id: str) -> dict[str, str]:
    folder = tailor.application_dir(job_id)
    out: dict[str, str] = {}
    for key, name in (("cv", "cv.md"), ("cover", "cover.md")):
        path = folder / name
        if path.is_file():
            out[key] = str(path)
    return out


def _fill_path(job_id: str) -> Path:
    return tailor.application_dir(job_id) / "fill.json"


def write_result(job_id: str, *, url: str, status: str,
                 plan: Optional[dict[str, list[dict[str, Any]]]] = None,
                 screenshot: Optional[str] = None, submitted: bool = False,
                 error: str = "") -> dict[str, Any]:
    """Record what happened in ``applications/<job_id>/fill.json`` (0600)."""
    plan = plan or {"fill": [], "check": [], "blank": [], "skip": []}
    data = {
        "job_id": str(job_id), "url": str(url or ""), "status": str(status),
        "submitted": bool(submitted), "error": str(error or ""),
        "filled": plan["fill"] + plan["check"], "blank": plan["blank"],
        "screenshots": [screenshot] if screenshot else [],
        "at": time.time(),
    }
    paths.ensure_private_dir(tailor.application_dir(job_id))
    paths.write_private(_fill_path(job_id), json.dumps(data, indent=2) + "\n")
    return data


def read_result(job_id: str) -> Optional[dict[str, Any]]:
    try:
        return json.loads(_fill_path(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def live(job_id: str) -> bool:
    with _LOCK:
        return str(job_id) in _SESSIONS


def start(job_id: str, *,
          ask: Optional[Callable[[approvals.ApprovalRequest], approvals.ApprovalDecision]] = None,
          browser: Optional[Any] = None,
          opener: Optional[Callable[[str], Any]] = None,
          notify: Optional[Callable[[dict[str, Any]], None]] = None,
          draft: Optional[Callable[[list[dict[str, str]], dict[str, Any], str],
                                  dict[str, dict[str, Any]]]] = None,
          overrides: Optional[dict[str, str]] = None,
          interactive: Optional[bool] = None) -> dict[str, Any]:
    """Open the application for one stored job, fill it, and (with card #2) submit.

    Returns a small result dict. The browser is left open for the owner unless the
    application was submitted. ``browser``/``opener``/``ask``/``draft`` are
    injectable so tests run with a fake browser and no Playwright or model call.
    """
    if not enabled():
        return {"ok": False, "job_id": job_id, "status": "disabled",
                "error": "career apply is disabled (FREEDA_CAREER_APPLY=0)"}
    if not career.enabled():
        return {"ok": False, "job_id": job_id, "status": "disabled",
                "error": "the career agent is disabled (FREEDA_CAREER=0)"}

    job = store.get(job_id)
    if job is None:
        return {"ok": False, "job_id": job_id, "status": "missing",
                "error": f"No job {job_id!r}"}
    if str(job.get("state")) != "tailored":
        return {"ok": False, "job_id": job_id, "status": "not_ready",
                "error": "tailor the job first (career_tailor draft)"}
    if not tailor.passed(job_id):
        return {"ok": False, "job_id": job_id, "status": "check_failed",
                "error": "the fabrication check has not passed; fix the CV or the draft"}

    url = str(job.get("canonical_url") or job.get("url") or "")
    if not url:
        return {"ok": False, "job_id": job_id, "status": "no_url",
                "error": "the stored job has no URL"}

    if interactive is None:
        interactive = approvals.BROKER.has_sink()
    if not interactive:
        return {"ok": False, "job_id": job_id, "status": "unattended",
                "error": "career_apply needs an interactive session with an approval UI"}

    ask = ask or _default_ask
    notify = notify if notify is not None else _default_notify
    manual = is_excluded(url)

    contact = prof.contact()
    files = _document_files(job_id)
    options = [{"id": "open", "label": "Open only"}] if manual else [
        {"id": "fill", "label": "Open and fill"}, {"id": "open", "label": "Open only"}]
    card1 = approvals.ApprovalRequest(
        title="Open an application",
        message=(f"{job.get('title') or '(no title)'} at {job.get('company') or '?'}\n{url}"
                 + (f"\nFiles: {', '.join(sorted(files.values()))}" if files else "")),
        kind="career_apply",
        question="Open this application?",
        approve_label="Cancel" if manual else "Open and fill",
        deny_label="Cancel",
        meta=[{"label": "job", "value": str(job.get("id") or "")},
              {"label": "score", "value": str(job.get("score") if job.get("score") is not None else "-")}],
        fields=_card1_fields(contact),
        options=options,
    )
    decision1 = ask(card1)
    if not decision1.approved:
        return {"ok": False, "job_id": job_id, "status": "denied",
                "error": decision1.reason or "declined", "job_id_unchanged": True}

    do_fill = (not manual) and decision1.option in ("", "fill")
    values = dict(contact)
    for key, value in dict(decision1.answers or {}).items():
        if isinstance(value, str) and value.strip():
            values[key] = value.strip()

    handle = browser if browser is not None else (opener or _open_default)(url)
    try:
        handle.open()
        handle.goto(url)
    except Exception as exc:  # noqa: BLE001 - a browser failure is a result, not a crash
        result = write_result(job_id, url=url, status="failed", error=f"{type(exc).__name__}: {exc}")
        _safe_close(handle)
        _announce(notify, job, "failed", result)
        return {"ok": False, "job_id": job_id, "status": "failed",
                "error": result["error"]}

    fields = handle.snapshot_fields()
    plan: dict[str, list[dict[str, Any]]] = {"fill": [], "check": [], "blank": [], "skip": []}
    shot: Optional[str] = None
    status = "opened"

    if do_fill:
        plan = plan_fill(fields, values, files)
        if overrides:
            plan = _apply_overrides(plan, fields, overrides)
        questions = career_answers.questions_to_answer(fields, plan, values)
        if questions:
            drafter = draft or career_answers.draft
            drafted = drafter(questions, job, prof.read_cv()) or {}
            plan, applied = career_answers.apply(plan, fields, drafted)
            career_answers.write_answers(job_id, applied)
        try:
            for row in plan["fill"]:
                if row["kind"] in ("cv", "cover"):
                    handle.upload(row["field_id"], row["value"])
                else:
                    handle.fill(row["field_id"], row["value"])
            for row in plan["check"]:
                handle.check(row["field_id"])
            shot_path = tailor.application_dir(job_id) / SCREENSHOT_NAME
            paths.ensure_private_dir(shot_path.parent)
            try:
                shot = handle.screenshot(shot_path)
            except Exception:  # noqa: BLE001 - a screenshot is best effort
                shot = None
        except Exception as exc:  # noqa: BLE001 - a filling failure stops the flow
            result = write_result(job_id, url=url, status="failed", plan=plan, screenshot=shot,
                                  error=f"{type(exc).__name__}: {exc}")
            _announce(notify, job, "failed", result)
            return {"ok": False, "job_id": job_id, "status": "failed", "error": result["error"]}

        decision2 = ask(_card2(job, plan, shot))
        submitted = bool(decision2.approved) and decision2.option != "leave"
        if submitted:
            buttons = handle.snapshot_buttons()
            submit_id = _pick_submit(buttons)
            if submit_id:
                try:
                    handle.submit(submit_id)
                    status = "submitted"
                except Exception as exc:  # noqa: BLE001
                    result = write_result(job_id, url=url, status="failed", plan=plan,
                                          screenshot=shot, error=f"{type(exc).__name__}: {exc}")
                    _announce(notify, job, "failed", result)
                    return {"ok": False, "job_id": job_id, "status": "failed",
                            "error": result["error"]}
            else:
                status = "filled"   # no submit button found; leave the tab open
                plan["blank"].append({"field_id": "submit", "label": "submit button",
                                      "required": True})
        else:
            status = "filled"

    submitted = status == "submitted"
    result = write_result(job_id, url=url, status=status, plan=plan, screenshot=shot,
                          submitted=submitted)
    if submitted:
        store.set_state(job_id, "applied")
        _safe_close(handle)
    else:
        with _LOCK:
            _SESSIONS[str(job_id)] = handle
    _announce(notify, job, status, result)
    return {"ok": status in ("submitted", "filled", "opened"), "job_id": job_id,
            "status": status, "filled": len(result["filled"]),
            "blank": len(result["blank"]), "screenshot": shot}


def cancel(job_id: str) -> bool:
    """Close a browser left open for the owner. ``False`` if none was open."""
    with _LOCK:
        handle = _SESSIONS.pop(str(job_id), None)
    if handle is None:
        return False
    _safe_close(handle)
    existing = read_result(job_id)
    if existing:
        existing["status"] = "cancelled"
        existing["submitted"] = False
        existing["at"] = time.time()
        paths.write_private(_fill_path(job_id), json.dumps(existing, indent=2) + "\n")
    return True


def status(job_id: str) -> dict[str, Any]:
    """The stored result for a job, plus whether a browser is still open."""
    result = read_result(job_id) or {}
    return {"job_id": str(job_id), **result, "open": live(job_id)}


FORM_NAME = "form.json"


def _form_path(job_id: str) -> Path:
    return tailor.application_dir(str(job_id)) / FORM_NAME


def read_form(job_id: str) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(_form_path(job_id).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _preview_browser(url: str) -> "CareerBrowser":
    """A throwaway headless context, so a preview never locks the owner's profile."""
    return CareerBrowser(url, user_data_dir=Path(tempfile.mkdtemp(prefix="freeda-form-")),
                         headless=True)


def preview(job_id: str, *, opener: Optional[Callable[[str], Any]] = None,
            refresh: bool = False) -> dict[str, Any]:
    """Snapshot a posting's form headlessly and plan the fill. Never submits.

    The result is cached in ``applications/<job_id>/form.json`` (0600) and reused
    until ``refresh`` or the URL changes. Free-text questions are left blank
    (drafting them needs a model call); the owner can type any value and the
    apply flow will use it.
    """
    job = store.get(str(job_id))
    if job is None:
        return {"ok": False, "error": f"No job {job_id!r}"}
    url = str(job.get("canonical_url") or job.get("url") or "")
    if not url:
        return {"ok": False, "error": "the stored job has no URL"}
    if is_excluded(url):
        return {"ok": False, "manual": True,
                "error": "this site is opened for you to finish by hand"}
    cached = read_form(job_id)
    if cached and not refresh and cached.get("url") == url:
        return cached
    browser = None
    try:
        browser = opener(url) if opener is not None else _preview_browser(url)
        browser.open()
        browser.goto(url)
        fields = browser.snapshot_fields()
    except Exception as exc:  # noqa: BLE001 - a failed snapshot is a result
        return {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    finally:
        if browser is not None:
            _safe_close(browser)
    plan = plan_fill(fields, prof.contact(), _document_files(job_id))
    data = {"ok": True, "job_id": str(job_id), "url": url,
            "fields": fields, "plan": plan, "generated_at": time.time()}
    paths.ensure_private_dir(tailor.application_dir(str(job_id)))
    paths.write_private(_form_path(job_id), json.dumps(data, indent=2) + "\n")
    return data


def _safe_close(handle: Any) -> None:
    try:
        if handle is not None and hasattr(handle, "close"):
            handle.close()
    except Exception:  # noqa: BLE001 - closing must never raise
        pass


def _announce(notify: Callable[[dict[str, Any]], None], job: dict[str, Any],
              status: str, result: dict[str, Any]) -> None:
    label = {"submitted": "Application submitted", "filled": "Application filled",
             "opened": "Application opened", "failed": "Application failed"}.get(
                 status, "Application update")
    notice = {"label": f"{label}: {job.get('company') or job.get('title') or 'job'}",
              "detail": result.get("error") or str(result.get("url") or ""),
              "tone": "warn" if status == "failed" else "info",
              "icon": "briefcase", "source": "career"}
    try:
        notify(notice)
    except Exception:  # noqa: BLE001 - a notice must not fail the apply
        pass
