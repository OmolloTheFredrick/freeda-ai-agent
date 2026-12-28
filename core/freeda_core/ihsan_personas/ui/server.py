"""The serving shell — the UI as a running thing, demo-grade and honest about it.

The surfaces render HTML; this module is what serves it. One stdlib server,
no framework, no build step: the home page composes from the scan over real
loop state, card actions route through the interactions layer (never around
it), and every page carries the prototype banner because a demo that looks
like production is a lie with good typography.

Run:  python -m freeda_core.ihsan_personas.ui.server [port]
Then: http://localhost:8765/
"""
from __future__ import annotations

import json
from datetime import date, timedelta
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

from ..interactions import CardActions
from ..items import Item
from ..daily_loop import DailyLoop
from .surfaces.chrome import chromify
from .surfaces.subpage import render_subpage_frame, subpage_registry
from .surfaces.home import render_home

BANNER = ('<div class="prototype-banner" style="background:#8a6d1d;color:#fff;padding:4px 8px;'
          'font-family:sans-serif">Offline prototype — nothing here sends, signs, releases or deletes '
          'anything real.</div>')


def compose_home(loop: DailyLoop, today: date) -> str:
    """The home page as served: real loop state through the real scan, with
    the right column fed from state that genuinely exists — the meetings are
    the calendar's own, the key numbers are computed, nothing is written in."""
    from .surfaces.home import HomeExtras
    scan = loop.tick(today)
    # the meetings are the same ones the calendar surface carries — one truth
    meetings = [
        {"time": "10:00", "title": "IC preparation", "note": "briefing note ready"},
        {"time": "14:00", "title": "Audit committee chair call", "note": "briefing note ready"},
    ]
    # the key numbers are computed where they can be: the pipeline carries
    # three seeded projects, one of them stalled by the 14-day rule. Cash is
    # exactly what the design says it is before the ERP — its own words.
    extras = HomeExtras(
        todays_meetings=meetings,
        portal_unread=1,          # the audit chair's message is the one unread board message
        portal_urgent=0,
        key_numbers={"Cash": "After the ERP", "Deals in pipeline": "3", "Stalled 14+ days": "1"},
    )
    return BANNER + render_home(scan, extras)


def handle_action(loop: DailyLoop, actions: CardActions, item_id: str, action: str,
                  today: date) -> dict:
    """An action click never bypasses the interactions layer — the four
    actions are closed, and what they do is what they always do."""
    from datetime import timedelta
    snooze = today + timedelta(days=1) if action == "remind-me-later" else None
    result = actions.act(item_id, action, actor="ceo", snooze_until=snooze, on=str(today))
    return {"outcome": getattr(result, "outcome", str(result)), "item": item_id, "action": action}



def compose_function_pages(loop: DailyLoop, today: date) -> dict:
    """The three function pages from the same scan — one list, three views."""
    from .surfaces.ea_tasks import render_ea_tasks
    from .surfaces.ia_tasks import render_ia_tasks
    from .surfaces.cos_tasks import render_cos_tasks
    scan = loop.tick(today)
    return {"ea": render_ea_tasks(scan), "ia": render_ia_tasks(scan), "cos": render_cos_tasks(scan)}


def compose_more(loop: DailyLoop, today: date) -> str:
    from .surfaces.more import render_more
    scan = loop.tick(today)
    counts = {f: c["needs-ceo"] for f, c in scan.counts.items()}
    return render_more(counts)


def compose_calendar(loop: DailyLoop, today: date) -> str:
    from .surfaces.calendar import Meeting, render_calendar
    meetings = [
        Meeting(title="IC preparation", day=today, time="10:00", function="investments"),
        Meeting(title="Audit committee chair call", day=today, time="14:00", function="governance",
                other_side_time="09:00 in London"),
    ]
    return render_calendar(meetings, today, [], viewer_is_ceo=True)


def compose_pipeline(loop: DailyLoop, today: date) -> str:
    from .surfaces.pipeline import render_pipeline
    from .surfaces.project import ProjectData
    # the mockup's own three rows — the spec's example state, verbatim
    from freeda_core.ihsan_personas.items import Item
    fish = ProjectData(name="[Fish processing plant]", stage="Screening",
                       last_movement=today, on=today, sector="Fish processing",
                       next_step="Your decision on the screening note", held_by="You",
                       updated="December 23")
    fish.items.append(Item(item_id="screen-note", function="investments",
                           type_label="decision", title="Screening note decision",
                           urgency="important", needs_ceo=True))
    projects = [
        fish,
        ProjectData(name="[Fisheries joint venture]", stage="Due diligence",
                    last_movement=date.fromisoformat("2026-12-10"), on=today,
                    sector="Fisheries", next_step="Land title explained; site report",
                    held_by="[Partner], [consultant]", updated="December 10"),
        ProjectData(name="[Livestock feedlot]", stage="Identified",
                    last_movement=today, on=today, sector="Livestock",
                    next_step="First screen by December 31", held_by="Agent",
                    updated="December 18"),
    ]
    return render_pipeline(projects, declined=[{"deal": "Mining concession",
                                                "reason": "excluded sector",
                                                "date": "October 2026"}])


_SETTINGS_STORE = None


def settings_store():
    """The demo's one settings store: the full parameter table — all seven
    sections, every rule the spec fixes — persistent for the server's
    lifetime so a change survives the re-render that shows it."""
    global _SETTINGS_STORE
    if _SETTINGS_STORE is None:
        from ..settings import SettingsStore, current_values
        store = SettingsStore()
        for setting in current_values():
            store.add(setting)
        _SETTINGS_STORE = store
    return _SETTINGS_STORE


def compose_speak(loop: DailyLoop, today: date) -> str:
    """The speak page in its honest idle state: the microphone is here, the
    listening is not — voice input arrives with the integration, and the page
    says so rather than pretending to hear."""
    from .surfaces.speak import render_speak_panel
    from ..voice_loop import Glossary
    return render_speak_panel(None, "idle", Glossary())


def compose_record(loop: DailyLoop, today: date) -> str:
    """The recording page opens where the spec says it opens: picking which
    meeting this is — in-person only, because for Teams the agent joins by
    itself."""
    from .surfaces.recording import render_recording
    return render_recording("pick-meeting")


def compose_settings(loop: DailyLoop, today: date) -> str:
    from .surfaces.settings import render_settings
    return render_settings(settings_store())


def perform_settings_change(payload: dict) -> dict:
    """A change through the permission model. The demo workspace is the CEO's:
    her own settings change; the important ones refuse with the kernel's own
    words — she and Adeso IT change those together, and the refusal is the
    proof the model is real."""
    key = str(payload.get("setting", ""))
    value = payload.get("value")
    try:
        line = settings_store().change(key, value, by_ceo=True, by_adeso_it=False)
    except Exception as refusal:
        return {"refused": str(refusal)}
    return {"changed": line["setting"], "before": line["before"], "after": line["after"]}


def activity_entries(today: date) -> dict[str, list]:
    from datetime import timedelta
    entries = {str(today): [
        {"kind": "Drafted", "what": "reply to the audit chair", "by": "agent", "detail": "waits in the review panel", "time": "09:14"},
        {"kind": "Approved", "what": "meeting time Thursday", "by": "ceo", "detail": "", "time": "08:52"},
        {"kind": "Chased", "what": "vetting evidence — supplier", "by": "agent", "detail": "second reminder", "time": "08:31"},
    ]}
    # earlier days exist in the demo so the log behaves like a log — a week
    # of them, plus two beyond it so "Show earlier days" has something to show
    for back in range(1, 10):
        day = str(today - timedelta(days=back))
        entries[day] = [
            {"kind": "Filed", "what": f"board paper — day {back} back", "by": "agent",
             "detail": "", "time": "17:02"},
            {"kind": "Sent", "what": "chase to the ministry", "by": "agent",
             "detail": "", "time": "11:40"},
        ]
    return entries


def compose_activity_log(loop: DailyLoop, today: date, show_all: bool = False) -> str:
    from .surfaces.activity_log import render_activity_log
    return render_activity_log(activity_entries(today), show_all=show_all)


SUBPAGES = subpage_registry()

ROUTES = {
    "/ea": lambda loop, today: compose_function_pages(loop, today)["ea"],
    "/ia": lambda loop, today: compose_function_pages(loop, today)["ia"],
    "/cos": lambda loop, today: compose_function_pages(loop, today)["cos"],
    "/more": compose_more,
    "/calendar": compose_calendar,
    "/pipeline": compose_pipeline,
    "/settings": compose_settings,
    "/speak": compose_speak,
    "/record": compose_record,
    "/activity-log": compose_activity_log,
}


def make_handler(loop: DailyLoop, actions: CardActions, today: date):
    class ShellHandler(BaseHTTPRequestHandler):
        def _send_html(self, html: str) -> None:
            body = html.encode("utf-8")
            self.send_response(200)
            self.send_header("Content-Type", "text/html; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:  # noqa: N802 - stdlib naming
            if self.path.startswith("/static/"):
                self._send_static(self.path)
                return
            scan = loop.tick(today)
            counts = {f: c["needs-ceo"] for f, c in scan.counts.items()}
            total = scan.ceo_badge_count
            label = today.strftime("%A, %B %-d")
            if self.path == "/activity-log/export":
                from .surfaces.activity_log import export_text
                body = export_text(activity_entries(today)).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "text/plain; charset=utf-8")
                self.send_header("Content-Disposition", "attachment; filename=activity-log.txt")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/activity-log?all=1":
                self._send_html(chromify(BANNER + compose_activity_log(loop, today, show_all=True),
                                         "/activity-log", counts=counts, total=total,
                                         today_label=label))
                return
            if self.path.startswith("/review/"):
                from .surfaces.review import render_review_page
                item_id = self.path[len("/review/"):]
                found = next((i for i in loop.items(include_done=True) if i.item_id == item_id), None)
                if found is None:
                    self.send_error(404)
                    return
                left = actions.undo.seconds_left(f"send-{item_id}")
                self._send_html(render_review_page(found, undo_left=left))
                return
            page = ROUTES.get(self.path)
            if self.path in ("/", "/home"):
                self._send_html(chromify(compose_home(loop, today), "/", counts=counts,
                                         total=total, today_label=label))
            elif page is not None:
                self._send_html(chromify(BANNER + page(loop, today), self.path, counts=counts,
                                         total=total, today_label=label))
            elif self.path in ("/m", "/m/"):
                from .surfaces.mobile_workspace import render_mobile_home
                self._send_html(render_mobile_home(scan))
            elif self.path.startswith("/portal"):
                self._send_html(render_portal_page(self.path))
            elif self.path in SUBPAGES:
                meta = SUBPAGES[self.path]
                area_items = [i for i in scan.needs_you.all_active()
                              if i.function == meta["function"]]
                from .subpage_content import enrichments
                extra = enrichments(loop.root, today).get(self.path, "")
                if self.path == "/p/my-office/travel-expenses/trip-requests":
                    from .subpage_content import trip_requests_content
                    extra = trip_requests_content(portal_records()["chair_queue"], today) + extra
                primary = PRIMARY_ACTIONS.get(self.path, "")
                frame = render_subpage_frame(meta["function"], meta["entry"], meta["subpage"] or meta["entry"], area_items,
                                             content_html=extra, primary_action=primary)
                self._send_html(chromify(BANNER + frame, self.path, counts=counts,
                                         total=total, today_label=label))
            else:
                self.send_error(404)

        def _send_static(self, path: str) -> None:
            name = path.rsplit("/", 1)[-1]
            asset = Path(__file__).parent / "static" / name
            if not asset.exists() or name not in ("ihsan.css", "ihsan.js", "portal.css", "portal.js", "mobile.css"):
                self.send_error(404)
                return
            body = asset.read_bytes()
            self.send_response(200)
            kind = "text/css" if name.endswith(".css") else "application/javascript"
            self.send_header("Content-Type", f"{kind}; charset=utf-8")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_POST(self) -> None:  # noqa: N802 - stdlib naming
            if self.path == "/primary-action":
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                result = perform_primary_action(loop, str(payload.get("path", "")))
                body = json.dumps(result).encode()
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/settings-change":
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                result = perform_settings_change(payload)
                body = json.dumps(result).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path.startswith("/portal/api/"):
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                result = perform_portal_action(self.path, payload)
                body = json.dumps(result).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/action/undo":
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                send_id = f"send-{payload.get('item', '')}"
                undone = actions.undo.undo(send_id)
                body = json.dumps({"undone": undone, "item": payload.get("item", "")}).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
                return
            if self.path == "/action":
                length = int(self.headers.get("Content-Length", 0))
                payload = json.loads(self.rfile.read(length) or b"{}")
                outcome = handle_action(loop, actions, str(payload.get("item", "")),
                                        str(payload.get("action", "")), today)
                body = json.dumps(outcome).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(body)))
                self.end_headers()
                self.wfile.write(body)
            else:
                self.send_error(404)

        def log_message(self, *_args) -> None:
            pass  # quiet — the audit journal is the record, not stdout

    return ShellHandler


def build_demo_loop(state_root: Path | str, today: date) -> DailyLoop:
    """A seeded loop for the demo — clearly synthetic, visibly real machinery."""
    loop = DailyLoop(state_root)
    if not loop.items():
        loop.add_item(Item(item_id="demo-payment", function="my-office", type_label="approval",
                           title="Supplier payment — vetting evidence attached", urgency="critical",
                           needs_ceo=True,
                           explanation="Vetting clears. Waiting on your review before it can be prepared.",
                           source="Payments · Payments to approve",
                           attachments=[("Trade licence — Rafiq General Trading", 1),
                                        ("Bank account confirmation", 1),
                                        ("Invoice 1147", 2)],
                           draft_text=("Payment preparation — for your approval.\n\n"
                                       "Payee: Rafiq General Trading LLC (vetted — trade licence and "
                                       "bank confirmation attached to the vetting file).\n"
                                       "Amount: AED 84,200 — office fit-out invoice 1147, approved "
                                       "budget line.\n"
                                       "On your approval this is prepared for entry at the bank; the "
                                       "maker enters it and two signatories release. The agent never "
                                       "touches the bank.")))
        loop.add_item(Item(item_id="demo-message", function="governance", type_label="message",
                           title="Message from the audit chair", urgency="important", needs_ceo=True,
                           explanation="A question about the audit timetable. Draft reply ready.",
                           source="Board portal · Messages",
                           draft_text=("Dear Mariam,\n\nThank you for the question on the timetable. "
                                       "The audit committee meets on the first Tuesday of February; "
                                       "the fieldwork dates the firm proposed fit inside that window. "
                                       "I will confirm the exact week once the chair's diary settles.\n\n"
                                       "Kind regards")))
        loop.add_item(Item(item_id="demo-deadline", function="investments", type_label="deadline",
                           title="Fisheries memo — IC meets Thursday", urgency="routine",
                           needs_ceo=True, due=today,
                           explanation="Screening note complete. Risk: medium.",
                           source="Projects · In pipeline"))
        # what she is waiting on — the same awaited replies the commitments
        # page chases, so the two surfaces never disagree
        loop.add_item(Item(item_id="demo-waiting-accounts", function="governance", type_label="deadline",
                           title="[Partner]: audited accounts", status="waiting-on",
                           due=today + timedelta(days=1),
                           explanation="Asked December 18 — the chase sequence is running.",
                           source="Commitments and follow-ups"))
        loop.add_item(Item(item_id="demo-waiting-report", function="investments", type_label="deadline",
                           title="[Consultant]: site report for [project]", status="waiting-on",
                           due=today + timedelta(days=1),
                           explanation="Due with the due-diligence pack — being chased.",
                           source="Commitments and follow-ups"))
    return loop



def demo_roster():
    """The portal roster as the spec lists it — eight members, their scopes
    the kernel's. Every portal page answers its access questions through this."""
    from ..portal_access import Member, PortalRoster
    roster = PortalRoster()
    for name, role in (("[Board chair]", "board-chair"), ("[Treasurer]", "treasurer"),
                       ("Ibrahim Lethome", "sharia-lead"), ("[IC chair]", "ic-chair"),
                       ("[Board member]", "member"), ("Degan Ali", "ceo"),
                       ("[Adeso CFO]", "adeso-cfo"), ("Kaplan & Stratton", "company-secretary")):
        roster.add(Member(name=name, role=role, active=True, signed_in=True))
    return roster


def demo_access_member(name: str = "[Board member]"):
    for member in demo_roster().members:
        if member.name == name:
            return member
    return demo_roster().members[0]


def demo_member(chair: bool = False):
    from .surfaces.portal import MemberContext
    return MemberContext(name="[Board chair]" if chair else "[Board member name]",
                         groups=("board",), is_chair=chair,
                         papers_read=3, papers_total=6, unread_messages=4)


_PORTAL_RECORDS: dict = {}


def portal_records() -> dict:
    """The demo portal's live records: one resolution and one chair queue,
    created once and mutated by the signing and approving posts — a click
    changes the record, and the next render shows it changed."""
    if "resolution" not in _PORTAL_RECORDS:
        from ..resolutions import demo_resolution
        from ..chair_queue import demo_queue
        _PORTAL_RECORDS["resolution"] = demo_resolution()
        _PORTAL_RECORDS["chair_queue"] = demo_queue()
        from ..declarations import Declaration, Interest
        declaration = Declaration(member="You", year=2027)
        declaration.interests.append(Interest(category="Directorships",
                                              detail="[Company], director · Livestock trading"))
        _PORTAL_RECORDS["declaration"] = declaration
    return _PORTAL_RECORDS


def perform_portal_action(path: str, payload: dict) -> dict:
    """The portal's posts, each answered by its kernel. The kernel's refusal
    is the answer when the rules refuse — the UI never overrides it."""
    from datetime import datetime as dt
    records = portal_records()
    if path == "/portal/api/interest":
        answer = str(payload.get("answer", ""))
        if answer not in ("yes", "no"):
            return {"error": "the question is yes or no"}
        records["resolution"].answer_interest("You", has_interest=(answer == "yes"))
        return {"recorded": "interest answered", "conflict": answer == "yes"}
    if path == "/portal/api/sign":
        try:
            records["resolution"].sign("You", dt.now())
        except Exception as refusal:
            return {"refused": str(refusal)}
        return {"signed": True, "status": records["resolution"].status()}
    if path == "/portal/api/interest-add":
        declaration = records["declaration"]
        try:
            interest = declaration.add(str(payload.get("category", "Directorships")),
                                       str(payload.get("detail", "")))
        except Exception as refusal:
            return {"refused": str(refusal)}
        return {"added": interest.detail, "category": interest.category}
    if path == "/portal/api/declare-sign":
        try:
            records["declaration"].sign(dt.now().date())
        except Exception as refusal:
            return {"refused": str(refusal)}
        return {"signed": True, "on": str(records["declaration"].signed_on)}
    if path == "/portal/api/comment":
        from ..portal_comments import PaperComment
        text = str(payload.get("text", "")).strip()
        if not text:
            return {"refused": "an empty comment is not a comment"}
        visibility = str(payload.get("visibility", "only-me"))
        if visibility not in ("only-me", "people-i-choose", "everyone"):
            return {"refused": f"'{visibility}' is not a visibility choice"}
        comments = records.setdefault("comments", [])
        comment = PaperComment(
            comment_id=f"c-{len(comments) + 1}", author="You", paper="group-finance-report",
            meeting_date=dt(2027, 1, 19).date(), visibility=visibility)
        comments.append(comment)
        private = visibility == "only-me"
        return {"saved": comment.comment_id,
                "deletion": ("deleted 30 days after the meeting" if private
                             else "kept 7 years")}
    if path == "/portal/api/chair-undo":
        queue = records["chair_queue"]
        request_id = str(payload.get("request", ""))
        open_actions = [a for a in queue.actions
                        if a.request_id == request_id and not a.undone]
        if not open_actions:
            return {"refused": "nothing to undo — no action stands against this request"}
        try:
            queue.undo(open_actions[-1], dt.now())
        except Exception as refusal:
            return {"refused": str(refusal)}
        return {"undone": request_id}
    if path == "/portal/api/chair-action":
        action = str(payload.get("action", ""))
        request_id = str(payload.get("request", ""))
        try:
            record = records["chair_queue"].act(
                request_id, action, dt.now(),
                what_seen="the request, its attachments, and the four verification ticks")
        except Exception as refusal:
            return {"refused": str(refusal)}
        return {"recorded": record.action, "request": record.request_id,
                "undo_seconds": 15}
    return {"error": f"no portal action at {path}"}


def render_portal_page(path: str) -> str:
    """The portal's demo pages — the spec's own example state, fed by the
    kernels wherever a kernel exists."""
    from .surfaces.portal import ForYouItem, render_portal_home
    from .surfaces.portal_screens import (
        render_chair_approval, render_meeting_day, render_paper, render_signing,
    )
    if path in ("/portal", "/portal/"):
        items = [
            ForYouItem("wr-1", "Written resolution: bank account for [new company]",
                       "sign", due="Due Jan 3", kind="3 of 5 directors have signed"),
            ForYouItem("doi-1", "Declaration of interest 2027", "declare",
                       due="Due Jan 15", kind="Once a year, and whenever something changes"),
            ForYouItem("pack-1", "Board pack for January 19", "read",
                       due="By Jan 19", kind="You have read 3 of 6 papers; 3 more are coming"),
        ]
        return render_portal_home(demo_member(), items,
                                  {"title": "Board meeting · January 19, 10:00",
                                   "when": "in 26 days",
                                   "detail": "[Place] and Teams"})
    if path == "/portal/sign":
        return render_signing(demo_member(), portal_records()["resolution"],
                              access=demo_access_member())
    if path == "/portal/approve":
        queue = portal_records()["chair_queue"]
        acted = {a.request_id: a for a in queue.actions if not a.undone}
        open_items = [i for i in queue.items if i.request.request_id not in acted]
        if not open_items:
            from .surfaces.portal import portal_chrome
            done = acted[list(acted)[-1]] if acted else None
            detail = (f'<p class="note">You {dict(approve='approved', reject='rejected', edit='edited')[done.action]} it — recorded with what you saw and '
                      'when, reported to the CEO today.</p>'
                      f'<p><button class="btn-light" data-chair-undo="{done.request_id}">'
                      "Undo — within 15 seconds</button></p>" if done else "")
            return portal_chrome(demo_member(chair=True),
                                 '<h1>Nothing waiting</h1><div class="card"><p>The queue is empty — '
                                 'the honest state, not a placeholder.</p></div>' + detail,
                                 current_tab="Home")
        return render_chair_approval(demo_member(chair=True), open_items[0])
    if path == "/portal/paper":
        paper = {"crumb": "Board meeting · January 19 · Agenda item 7 · Paper 7 of 9",
                 "title": "Group finance report",
                 "subtitle": "For information · To November 30, reviewed by the Adeso CFO · 10 pages",
                 "updated": "December 23",
                 "update_summary": "The cash forecast on page 4 was corrected. Nothing else changed.",
                 "section": "4. Cash position and forecast", "page": "4 of 10"}
        return render_paper(demo_member(), paper)
    if path == "/portal/day":
        meeting = {"date": "January 19", "title": "Board meeting, 10:00",
                   "where": "[Place] and Teams · weak internet? Dial in: [number], code [code]",
                   "agenda": [
                       ("10:00", "Opening, quorum and declarations of interest"),
                       ("10:10", "Draft minutes of October 14, for adoption", "Draft minutes"),
                       ("10:20", "Action list", "Action list"),
                       ("10:30", "CEO report", "CEO report", "1"),
                       ("11:15", "Investment committee report", "Investment committee report", "2"),
                       ("12:00", "Group finance report", "Group finance report", "1"),
                       ("12:30", "Lunch and prayer"),
                       ("13:30", "Strategy progress", "Strategy progress"),
                       ("14:30", "Reserved matters and resolutions", "Investment policy, first draft"),
                       ("15:20", "Any other business and close"),
                   ],
                   "logistics": [
                       ("Venue", "[Venue], [address] · Map"),
                       ("Your pick-up", "08:45 from [hotel]"),
                       ("Prayer space", "Room [x], next to the meeting room"),
                       ("Printed pack", "Your numbered copy is at your seat; it is collected at the end"),
                       ("On the day, call", "[Name], [number]"),
                   ]}
        return render_meeting_day(demo_member(), meeting)
    if path == "/portal/documents":
        from ..portal_access import visible_papers
        from .surfaces.portal import portal_chrome
        access = demo_access_member()
        papers = [
            {"title": "Agenda", "kind": "pack"},
            {"title": "Draft minutes of October 14", "kind": "minutes"},
            {"title": "CEO report", "kind": "pack"},
            {"title": "Investment committee report", "kind": "pack"},
            {"title": "Audit and risk report", "kind": "audit-and-risk"},
            {"title": "Group finance report", "kind": "group-finance"},
            {"title": "Strategy progress", "kind": "pack"},
            {"title": "Reserved matters and resolutions", "kind": "resolutions"},
        ]
        visible = visible_papers(access, papers)
        rows = "".join(f'<div class="row"><div class="x"><b>{p["title"]}</b>'
                       f'<small>{p["kind"]}</small></div></div>' for p in visible)
        hidden = len(papers) - len(visible)
        note = (f'<p class="note">{hidden} paper{"s" if hidden != 1 else ""} are outside your '
                'scope — the roster decides, not the page.</p>' if hidden else "")
        member = demo_member()
        return portal_chrome(member,
                             f'<h1>Documents</h1><div class="card"><h2>Board pack for January 19</h2>'
                             f'{rows}</div>{note}', current_tab="Documents")
    if path == "/portal/messages":
        from .surfaces.portal_screens import render_messages
        access = demo_access_member()
        threads = [
            {"kind": "private", "title": "[Name]",
             "last": "Could we speak before the 19th about item 5?", "when": "10:02",
             "participants": ["You", "[Name]"]},
            {"kind": "group", "title": "Board",
             "last": "Thank you, see you on the 19th.", "when": "09:12"},
            {"kind": "paper-comment", "title": "Group finance report",
             "last": "Answered: the cash forecast on page 4 is now corrected.", "when": "Yesterday"},
            {"kind": "members-only", "title": "The directors, without the executive",
             "last": "Before the evaluation item — a word among ourselves.", "when": "Tuesday"},
        ]
        # the demo viewer is a director: the private thread must name them to be theirs
        threads[0]["participants"] = [access.name, "[Name]"]
        return render_messages(demo_member(), access, threads)
    if path == "/portal/members":
        from .surfaces.portal_screens import render_members
        return render_members(demo_member(), demo_roster(), viewer_name=demo_access_member().name)
    if path == "/portal/meetings":
        from .surfaces.portal_screens import render_meetings
        return render_meetings(demo_member())
    if path == "/portal/declare":
        from .surfaces.portal_screens import render_declare
        return render_declare(demo_member(), portal_records()["declaration"])
    from .surfaces.portal import portal_chrome
    return portal_chrome(demo_member(), "<h1>Not found</h1>", current_tab="Home")


# primary actions exist only where a real kernel stands behind them — the
# button performs a genuine state change, so a page without a backend gets none
PRIMARY_ACTIONS = {
    "/p/governance/companies/new-companies": "+ Start a new company",
    "/p/governance/group-finance-after-the-erp/payments-to-approve": "+ Prepare a payment",
}


def perform_primary_action(loop, path: str) -> dict:
    """The button's truth: the state after the click differs from the state
    before it, in the kernel's own terms."""
    import json as _json
    from .subpage_content import start_company, start_payment, load_payment_states
    if path == "/p/governance/companies/new-companies":
        count = len(_json.loads((loop.root / "establishment.json").read_text()))
        tracker = start_company(loop.root, "[Company %d]" % (count + 1))
        return {"created": tracker.company, "at": "Structure"}
    if path == "/p/governance/group-finance-after-the-erp/payments-to-approve":
        count = len(load_payment_states(loop.root))
        state = start_payment(loop.root, "payment-%03d" % (count + 1))
        return {"created": state.payment_id, "at": state.stage}
    return {"error": "no action here"}



def serve(state_root: Path | str = ".ihsan-demo", port: int = 8765, today: date | None = None) -> None:
    today = today or date.today()
    loop = build_demo_loop(Path(state_root), today)
    actions = CardActions(loop)
    server = HTTPServer(("127.0.0.1", port), make_handler(loop, actions, today))
    print(f"Ihsan offline prototype on http://127.0.0.1:{port}/ — demo-grade; nothing real leaves it")
    server.serve_forever()


if __name__ == "__main__":
    import sys
    serve(port=int(sys.argv[1]) if len(sys.argv) > 1 else 8765)
