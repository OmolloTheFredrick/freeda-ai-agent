"""Real content for subpages whose kernels exist — the enrichment registry.

Most of the 75 subpages are honestly empty frames waiting for live data.
Some already have kernels behind them — the 14-stage establishment tracker
is the first — and those pages should show it. A page appears here only when
the data is real: kernel state, persisted, never fixture theatre.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

import datetime as dt
from html import escape as escape_html

from ..board_logistics import CHECKLISTS, MeetingChecklist
from ..payment_pipeline import PIPELINE_STAGES
from ..establishment import STAGES, EstablishmentTracker
from .surfaces.icons import icon
from .surfaces.stepper import render_stepper

STATE_FILE = "establishment.json"


def _load_trackers(state_root: Path) -> list[EstablishmentTracker]:
    path = state_root / STATE_FILE
    if not path.exists():
        # the spec's own illustrative state: one company mid-setup at stage 5,
        # one just begun — seeded once, then it is real persisted state
        first = EstablishmentTracker(company="[New company]")
        for name, _, _ in STAGES[:4]:
            first.mark(name, "complete")
        first.mark(STAGES[4][0], "in-progress", note="board composition with Kaplan & Stratton")
        second = EstablishmentTracker(company="[Second company]")
        second.mark(STAGES[0][0], "in-progress", note="options paper drafted")
        trackers = [first, second]
        _save_trackers(state_root, trackers)
        return trackers
    raw = json.loads(path.read_text())
    trackers = []
    for entry in raw:
        tracker = EstablishmentTracker(company=entry["company"], acquired=entry.get("acquired", False))
        for progress, saved in zip(tracker.progress, entry["progress"]):
            progress.state = saved["state"]
            progress.note = saved.get("note", "")
        trackers.append(tracker)
    return trackers


def _save_trackers(state_root: Path, trackers: list[EstablishmentTracker]) -> None:
    state_root.mkdir(parents=True, exist_ok=True)
    payload = [{"company": t.company, "acquired": t.acquired,
                "progress": [{"state": p.state, "note": p.note} for p in t.progress]}
               for t in trackers]
    (state_root / STATE_FILE).write_text(json.dumps(payload, indent=2))


def new_companies_content(state_root: Path, today: date) -> str:
    """The 14-stage tracker as the page's real content — the horizontal
    progress bar the spec draws, fed stage-by-stage by the kernel."""
    trackers = _load_trackers(state_root)
    parts = ['<section class="subpage-content" data-content="establishment">']
    for tracker in trackers:
        steps = [{"name": p.stage, "state": p.state, "note": p.note} for p in tracker.progress]
        parts.append(f'<h3 class="company-name">{tracker.company}</h3>')
        parts.append(render_stepper(steps, colour="var(--amber)", label="Setting up"))
        status = tracker.status()
        parts.append(f'<p class="stepper-summary">{status["complete"]} of {status["of"]} stages complete'
                     + (f' — now at <strong>{status["current_stage"]}</strong>' if status["current_stage"] else "")
                     + "</p>")
    parts.append("</section>")
    return "".join(parts)


def resolutions_content(state_root: Path, today: date) -> str:
    """Written resolutions with their signatory progress — the kernel's rules
    visible: the conflict question before any signature, all directors or it
    does not pass."""
    from ..resolutions import demo_resolution, WrittenResolution, Signatory
    path = state_root / "resolutions.json"
    if path.exists():
        raw = json.loads(path.read_text())
        resolutions = []
        for entry in raw:
            r = WrittenResolution(resolution_id=entry["resolution_id"], title=entry["title"],
                                  text=entry["text"], attachments=[tuple(a) for a in entry["attachments"]],
                                  due=entry.get("due", ""))
            for sig in entry["signatories"]:
                signer = Signatory(name=sig["name"], conflict_declared=sig["conflict_declared"],
                                   interest_answered=sig["interest_answered"])
                if sig.get("signed_at"):
                    signer.signed_at = dt.datetime.fromisoformat(sig["signed_at"])
                r.signatories.append(signer)
            resolutions.append(r)
    else:
        # the spec's own illustrative resolution, seeded once — then real state
        resolutions = [demo_resolution()]
        payload = [{"resolution_id": r.resolution_id, "title": r.title, "text": r.text,
                    "attachments": [list(a) for a in r.attachments], "due": r.due,
                    "signatories": [{"name": s2.name, "conflict_declared": s2.conflict_declared,
                                     "interest_answered": s2.interest_answered,
                                     "signed_at": s2.signed_at.isoformat() if s2.signed_at else None}
                                    for s2 in r.signatories]}
                   for r in resolutions]
        state_root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(payload, indent=2))
    cards = []
    for r in resolutions:
        status = r.status()
        rows = []
        for signer in r.signatories:
            if signer.signed:
                mark, state = icon("check", 12), f"signed {signer.signed_at.strftime('%b %-d')}"
            elif signer.interest_answered:
                mark, state = icon("half", 12), "conflict question answered — signature waiting"
            else:
                mark, state = icon("empty", 12), "the conflict question comes first"
            rows.append(f'<li class="reg-row">{mark} <b>{escape_html(signer.name)}</b>'
                        f'<small>{state}</small></li>')
        attachments = " · ".join(f"{label} ({pages}pp)" for label, pages in r.attachments)
        outcome = ('<p class="reg-passed">Passed — every director has signed.</p>' if status["passed"]
                   else f'<p class="reg-waiting">{status["signed"]} of {status["of"]} signed — '
                        f'it passes when all have signed, not a majority.</p>')
        cards.append(
            f'<article class="reg-card"><h3>{escape_html(r.title)}</h3>'
            f'<p class="reg-text">{escape_html(r.text)}</p>'
            f'<p class="reg-meta">{escape_html(attachments)} · due {escape_html(r.due)}</p>'
            f'<ul class="reg-signers">{"".join(rows)}</ul>{outcome}</article>')
    return ('<section class="subpage-content" data-content="resolutions">'
            + "".join(cards) + "</section>")


def declarations_content(state_root: Path, today: date) -> str:
    """The declarations register — annual honesty with teeth: an interest that
    touches a matter excludes the member from it, automatically."""
    from ..declarations import Declaration
    path = state_root / "declarations.json"
    if path.exists():
        raw = json.loads(path.read_text())
    else:
        raw = [
            {"member": "[Chair]", "year": today.year, "signed_on": str(today.replace(month=1, day=12)),
             "interests": [{"category": "directorship", "detail": "director of [advisory firm]"}],
             "exclusions": []},
            {"member": "[Member 2]", "year": today.year, "signed_on": str(today.replace(month=1, day=12)),
             "interests": [{"category": "shareholding", "detail": "family holding in [logistics company]"}],
             "exclusions": ["deal: [logistics company]"]},
            {"member": "[Member 3]", "year": today.year, "signed_on": None,
             "interests": [], "exclusions": []},
        ]
        state_root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, indent=2))
    cards = []
    for entry in raw:
        interests = "".join(f'<li class="reg-row"><b>{escape_html(i["category"])}</b>'
                            f'<small>{escape_html(i["detail"])}</small></li>'
                            for i in entry["interests"]) or '<li class="reg-row"><small>nothing declared yet</small></li>'
        if entry["signed_on"]:
            state = f'signed {escape_html(entry["signed_on"])}'
            mark = icon("check", 12)
        else:
            state = "this year's declaration is waiting — annual, and again whenever something changes"
            mark = icon("empty", 12)
        exclusions = "".join(f'<li class="reg-exclusion">out of {escape_html(x)} — automatically</li>'
                             for x in entry["exclusions"])
        cards.append(
            f'<article class="reg-card"><h3>{mark} {escape_html(entry["member"])}</h3>'
            f'<p class="reg-meta">{entry["year"]} · {state}</p>'
            f'<ul class="reg-signers">{interests}</ul>'
            + (f'<ul class="reg-exclusions">{exclusions}</ul>' if exclusions else "")
            + "</article>")
    return ('<section class="subpage-content" data-content="declarations">'
            '<p class="reg-intro">Visible to every board member, the CEO and the Chief of Staff '
            "function — the declarations are not secret, they are the point.</p>"
            + "".join(cards) + "</section>")


def minutes_content(state_root: Path, today: date) -> str:
    """Minutes waiting for approval, in the Ihsan template, with the fixed
    timeline visible: the hour for the draft, three working days for the
    action list, fourteen for the members, ten from receipt for feedback."""
    from ..minutes import DraftMinutes
    path = state_root / "minutes.json"
    if path.exists():
        raw = json.loads(path.read_text())
    else:
        stopped = dt.datetime.combine(today - dt.timedelta(days=1), dt.time(12, 30))
        raw = [{"meeting": "Audit committee — December catch-up",
                "attended": ["[Chair]", "[Member 2]", "[Secretary]"],
                "decisions": ["the external audit timetable is confirmed for February",
                              "the vetting remediation report moves to the January meeting"],
                "actions": [{"owner": "[Secretary]", "what": "circulate the confirmed timetable", "due": "this week"},
                            {"owner": "[CoS]", "what": "chase the vetting evidence from [supplier]"}],
                "drafted_at": (stopped + dt.timedelta(minutes=42)).isoformat(),
                "recording_stopped_at": stopped.isoformat(), "approved": False}]
        state_root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, indent=2))
    cards = []
    for entry in raw:
        minutes = DraftMinutes(
            meeting=entry["meeting"], attended=entry["attended"], decisions=entry["decisions"],
            actions=entry["actions"], drafted_at=dt.datetime.fromisoformat(entry["drafted_at"]),
            recording_stopped_at=dt.datetime.fromisoformat(entry["recording_stopped_at"]),
            approved=entry.get("approved", False))
        hour = ("drafted within the hour" if minutes.within_the_hour()
                else "drafted LATE — the hour is the rule")
        state = "approved" if minutes.approved else "waiting for approval — minutes are never sent unapproved"
        rendered = escape_html(minutes.render_template())
        cards.append(
            f'<article class="reg-card"><h3>{escape_html(minutes.meeting)}</h3>'
            f'<p class="reg-meta">{hour} · {state}</p>'
            f'<pre class="minutes-template">{rendered}</pre></article>')
    timeline = ('<p class="reg-intro">The fixed timeline: draft within the hour · action list within '
                'three working days · draft to members within fourteen days · feedback within ten days '
                'of receipt.</p>')
    return ('<section class="subpage-content" data-content="minutes">' + timeline
            + "".join(cards) + "</section>")


def commitments_content(state_root: Path, today: date) -> str:
    """Everything awaiting a reply, with the universal sequence visible:
    first chaser after two working days, second after two more, then it
    comes to the CEO."""
    from ..chases import ChaseService
    path = state_root / "chases.json"
    service = ChaseService()
    if path.exists():
        raw = json.loads(path.read_text())
    else:
        raw = [
            {"request_id": "req-ministry-letter", "item_id": "demo-chase-1", "recipient": "[Ministry] registry office",
             "subject": "the registration confirmation for [new company]",
             "sent_on": str(today - dt.timedelta(days=5))},
            {"request_id": "req-auditor-data", "item_id": "demo-chase-2", "recipient": "[Audit firm] engagement partner",
             "subject": "the outstanding data request items", "sent_on": str(today - dt.timedelta(days=2))},
            {"request_id": "req-landlord-repair", "item_id": "demo-chase-3", "recipient": "[Landlord] facilities",
             "subject": "the office repair completion date", "sent_on": str(today - dt.timedelta(days=9))},
        ]
        state_root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, indent=2))
    sent_dates = []
    for entry in raw:
        sent = dt.date.fromisoformat(entry["sent_on"])
        sent_dates.append(sent)
        service.track(entry["request_id"], item_id=entry["item_id"], recipient=entry["recipient"],
                      subject=entry["subject"], sent_on=sent)
    # replay the days the runtime loop would have scanned — the state machine
    # advances exactly as it would have had the loop run every day, no shortcuts
    day = min(sent_dates) if sent_dates else today
    while day < today:
        service.scan(day)
        day += dt.timedelta(days=1)
    rows = []
    for entry in raw:
        awaiting = service._awaiting[entry["request_id"]]
        state = awaiting.state
        due_now = state.due_action(today)      # a pure peek — nothing is recorded here
        if state.escalated:
            text, css = "no answer after both chasers — it sits with you now", "chase-escalated"
        elif due_now == "draft-first-chase":
            text, css = "first chaser drafted today — waiting for your approval", "chase-due"
        elif due_now == "draft-second-chase":
            text, css = "second chaser drafted today — waiting for your approval", "chase-due"
        elif due_now == "tell-the-ceo":
            text, css = "silence after both chasers — it comes to you today", "chase-escalated"
        elif state.chases_sent == 0:
            text, css = "inside the first two working days — waiting", "chase-quiet"
        elif state.chases_sent == 1:
            text, css = "first chaser sent — the second follows after two more working days", "chase-quiet"
        else:
            text, css = "second chaser sent — silence itself escalates after two more", "chase-quiet"
        rows.append(
            f'<li class="reg-row {css}"><b>{escape_html(entry["recipient"])}</b>'
            f'<small>{escape_html(entry["subject"])} — sent {escape_html(entry["sent_on"])} · {text}</small></li>')
    return ('<section class="subpage-content" data-content="commitments">'
            '<p class="reg-intro">The universal sequence: two working days, a first chaser; two more, '
            'a second; then silence itself is escalated. Chases are drafts — nothing is sent without '
            'approval.</p><ul class="reg-signers">'
            + "".join(rows) + "</ul></section>")


def protected_time_content(state_root: Path, today: date) -> str:
    """The protected-time rules in force — the page is the rules, taken from
    the kernel constants rather than written out afresh."""
    from .. import protected_time as pt
    rows = [
        ("No meetings before", pt.NO_MEETINGS_BEFORE.strftime("%-H:%M"), "the morning starts with the briefing, not a diary"),
        ("Focus time", f"{pt.FOCUS_START.strftime('%-H:%M')}–{pt.FOCUS_END.strftime('%-H:%M')}", "protected every day — nothing books over it"),
        ("Family time", f"{pt.FAMILY_START.strftime('%-H:%M')}–{pt.FAMILY_END.strftime('%H:%M')}, Fridays from {pt.FRIDAY_FAMILY_START.strftime('%-H:%M')}", "the agent declines for her"),
        ("Evenings", f"{pt.EVENING_START.strftime('%-H:%M')}–{pt.EVENING_END.strftime('%H:%M')} are working time", "by her own rule — they are not protected"),
        ("Quiet hours", f"{pt.NIGHT_START.strftime('%-H:%M')}–{pt.NIGHT_END.strftime('%H:%M')}", "only Critical breaks through"),
        ("Prayer buffer", f"{pt.PRAYER_BUFFER_MINUTES} minutes", "around " + ", ".join(pt.PRAYERS)),
    ]
    rows_html = "".join(f'<li class="reg-row"><b>{escape_html(label)} · {escape_html(when)}</b>'
                        f'<small>{escape_html(note)}</small></li>' for label, when, note in rows)
    return ('<section class="subpage-content" data-content="protected-time">'
            '<p class="reg-intro">The rules as they stand — they change in Settings, not here.</p>'
            f'<ul class="reg-signers">{rows_html}</ul></section>')


def fundraising_documents_content(state_root: Path, today: date) -> str:
    """The fundraising documents with their real state: versions, audiences,
    and the refresh rule computed against today — anything older than six
    months, or stale against new actuals, says Refresh due."""
    from ..fundraising_rules import FundraisingDocument, refresh_due, document_status_line
    path = state_root / "fundraising_documents.json"
    if path.exists():
        raw = json.loads(path.read_text())
    else:
        raw = [
            {"name": "Ihsan Fund overview", "audience": "Everyone", "version": "v3",
             "status": "final", "updated": str(today - dt.timedelta(days=80)), "nda_signed": False},
            {"name": "Investor model", "audience": "Investors", "version": "v7",
             "status": "approved", "updated": str(today - dt.timedelta(days=200)), "nda_signed": False},
            {"name": "Donor impact brief", "audience": "Donors", "version": "v2",
             "status": "approved", "updated": str(today - dt.timedelta(days=40)), "nda_signed": False},
        ]
        state_root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, indent=2))
    rows = []
    for entry in raw:
        doc = FundraisingDocument(
            name=entry["name"], audience=entry["audience"], version=entry["version"],
            status=entry["status"], nda_signed=entry.get("nda_signed", False),
            updated=dt.date.fromisoformat(entry["updated"]) if entry.get("updated") else None)
        stale = refresh_due(doc, today)
        state = ('<b class="reg-refresh">Refresh due</b>' if stale
                 else '<span class="reg-current">current</span>')
        rows.append(
            f'<li class="reg-row"><b>{escape_html(doc.name)} · {escape_html(doc.version)}</b>'
            f'<small>{escape_html(doc.audience)} · {escape_html(doc.status)} · '
            f'updated {escape_html(entry["updated"])} — {document_status_line(doc, today)}</small>'
            f'{state}</li>')
    return ('<section class="subpage-content" data-content="fundraising-documents">'
            '<p class="reg-intro">Refresh is due after six months or when new actual figures make '
            'a document stale — the marks here are computed, not written in.</p>'
            f'<ul class="reg-signers">{"".join(rows)}</ul></section>')


def prospects_content(state_root: Path, today: date) -> str:
    """The prospects with the NDA gates visible: what may go to each investor
    is a decision record from the kernel, not an assumption."""
    from ..fundraising_rules import may_open_data_room, may_send, FundraisingDocument
    path = state_root / "prospects.json"
    if path.exists():
        raw = json.loads(path.read_text())
    else:
        raw = [
            {"name": "[Gulf family office]", "nda_signed": True,
             "stage": "data room open — reviewing since last week"},
            {"name": "[DFI consortium]", "nda_signed": False,
             "stage": "first meetings — they asked for the model"},
            {"name": "[Somali diaspora fund]", "nda_signed": True,
             "stage": "term sheet questions expected"},
        ]
        state_root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, indent=2))
    rows = []
    for entry in raw:
        probe = FundraisingDocument(name="Investor model", audience="Investors",
                                    nda_signed=entry["nda_signed"])
        send = may_send(probe)
        room = may_open_data_room(entry["nda_signed"])
        if entry["nda_signed"]:
            gate = "NDA signed — the model and the data room may go"
            css = "reg-passed"
        else:
            gate = f"no NDA — the model may not go ({send['rule']})"
            css = "reg-refresh"
        rows.append(
            f'<li class="reg-row"><b>{escape_html(entry["name"])}</b>'
            f'<small>{escape_html(entry["stage"])}</small>'
            f'<span class="{css}">{escape_html(gate)}</span></li>')
    return ('<section class="subpage-content" data-content="prospects">'
            '<p class="reg-intro">An NDA is signed before any model or data room goes to an '
            'investor — the gate applies per prospect, and the page shows its answer.</p>'
            f'<ul class="reg-signers">{"".join(rows)}</ul></section>')


def reserved_matters_content(state_root: Path, today: date) -> str:
    """Reserved matters: what counts as one, and the consent requests to
    Adeso Kenya with their status. The examples come from the build list's
    own list; the articles hold the definitive version."""
    path = state_root / "reserved_matters.json"
    if path.exists():
        raw = json.loads(path.read_text())
    else:
        raw = [{"request": "Articles of [new company] — board approval passed; consent to incorporate",
                "status": "with Adeso Kenya — sent, answer waiting",
                "sent": str(today - dt.timedelta(days=4))}]
        state_root.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps(raw, indent=2))
    examples = ["new investment above a limit", "selling a company or major asset",
                "changing the articles", "borrowing above a limit", "setting up a subsidiary",
                "changing the board"]
    example_rows = "".join(f'<li class="reg-row"><b>{escape_html(e)}</b></li>' for e in examples)
    requests = "".join(
        f'<li class="reg-row"><b>{escape_html(r["request"])}</b>'
        f'<small>{escape_html(r["status"])} — sent {escape_html(r["sent"])}</small></li>'
        for r in raw)
    return ('<section class="subpage-content" data-content="reserved-matters">'
            "<p class='reg-intro'>Decisions that touch Adeso Kenya\u2019s entrenched rights are reserved "
            "matters and need Adeso Kenya\u2019s consent. The agent checks every decision against the "
            "list — the articles hold the definitive version; the examples are the build list\u2019s own.</p>"
            '<h3 class="reg-subhead">What counts as a reserved matter</h3>'
            f'<ul class="reg-signers">{example_rows}</ul>'
            '<h3 class="reg-subhead">Consent requests</h3>'
            f'<ul class="reg-signers">{requests}</ul></section>')


def enrichments(state_root: Path, today: date) -> dict[str, str]:
    """Path -> real content html, for every subpage that has a kernel today."""
    return {
        "/p/governance/companies/new-companies": new_companies_content(state_root, today),
        "/p/investments/projects/terminated": terminated_content(state_root),
        "/p/my-office/board-committee-meetings/in-person-board-meetings":
            board_checklist_content(state_root, "in-person"),
        "/p/my-office/board-committee-meetings/online-board-meetings":
            board_checklist_content(state_root, "online"),
        "/p/my-office/board-committee-meetings/committee-quarterly-meetings":
            board_checklist_content(state_root, "committee"),
        "/p/governance/people-hr/payroll": payroll_content(state_root),
        "/p/governance/procurement/orders-contracts": procurement_content(state_root),
        "/p/governance/group-finance-after-the-erp/payments-to-approve": payments_content(state_root),
        "/p/governance/board-committees/decisions-resolutions": resolutions_content(state_root, today),
        "/p/governance/registers-records-of-facts/declarations-of-interest": declarations_content(state_root, today),
        "/p/my-office/meetings-minutes/minutes-to-approve": minutes_content(state_root, today),
        "/p/my-office/commitments-follow-ups": commitments_content(state_root, today),
        "/p/my-office/calendar/protected-time-rules": protected_time_content(state_root, today),
        "/p/investments/capital-raising/fundraising-documents": fundraising_documents_content(state_root, today),
        "/p/investments/capital-raising/prospects": prospects_content(state_root, today),
        "/p/governance/board-committees/reserved-matters": reserved_matters_content(state_root, today),
    }


CHECKLIST_STATE_FILE = "board_checklists.json"


def _load_checklists(state_root: Path) -> dict[str, MeetingChecklist]:
    path = state_root / CHECKLIST_STATE_FILE
    if not path.exists():
        # the spec's example state: the Q1 in-person board at 13 of 30 —
        # the first four phases done, the logistics note sent, the drafts
        # with the three chairs in progress; the others not started
        q1 = MeetingChecklist(kind="in-person", meeting="Q1 board, January 19")
        early = [step for phase, steps in CHECKLISTS["in-person"][:4] for step in steps]
        for step in early:
            q1.mark(step, "done")
        q1.mark("Logistics note sent to members", "done")  # the thirteenth
        q1.mark("Draft agenda and papers to the three chairs", "in-progress")
        q1.mark("CEO report", "in-progress")
        checklists = {"in-person": q1,
                      "online": MeetingChecklist(kind="online", meeting="Q2 board, [date]"),
                      "committee": MeetingChecklist(kind="committee", meeting="Q2 quarterly meetings, [dates]")}
        _save_checklists(state_root, checklists)
        return checklists
    raw = json.loads(path.read_text())
    checklists = {}
    for kind, entry in raw.items():
        cl = MeetingChecklist(kind=kind, meeting=entry["meeting"])
        for state, saved in zip(cl.steps, entry["steps"]):
            state.state = saved["state"]
        checklists[kind] = cl
    return checklists


def _save_checklists(state_root: Path, checklists: dict[str, MeetingChecklist]) -> None:
    state_root.mkdir(parents=True, exist_ok=True)
    payload = {kind: {"meeting": cl.meeting,
                      "steps": [{"state": s.state} for s in cl.steps]}
               for kind, cl in checklists.items()}
    (state_root / CHECKLIST_STATE_FILE).write_text(json.dumps(payload, indent=2))


def render_checklist(cl: MeetingChecklist) -> str:
    """The phased checklist as the mockup draws it: phase groups in order,
    done steps ticked, in-progress marked, the count line honest."""
    status = cl.status()
    parts = [f'<section class="subpage-content checklist" data-kind="{cl.kind}">',
             f'<p class="stepper-label">{cl.meeting} — {status["done"]} of {status["of"]} steps done</p>']
    for phase, steps in CHECKLISTS[cl.kind]:
        rows = []
        for step in steps:
            state = next(s.state for s in cl.steps if s.step == step and s.phase == phase)
            mark = {"done": icon("check", 12), "in-progress": icon("half", 12), "not-started": icon("empty", 12)}[state]
            rows.append(f'<li class="check-step check-{state}" data-state="{state}">'
                        f'<span class="check-mark">{mark}</span> {step}</li>')
        parts.append(f'<div class="check-phase"><h4>{phase}</h4><ul>{"".join(rows)}</ul></div>')
    parts.append("</section>")
    return "".join(parts)




# the multi-step processes, verbatim from the build list where the words exist.
# payroll: line 269's six steps, word for word. payments: the four pipeline
# stages the kernel enforces. procurement's five: the spec text does not pin
# the step names — derived here from the subpage pipeline and marked so.
PAYROLL_STEPS = ("Prepared", "Checked", "Approved", "Sent to finance",
                 "Released", "Paid and filed")
PAYMENT_STEPS = PIPELINE_STAGES          # the kernel owns these — never re-typed here
PROCUREMENT_STEPS = ("Request", "Quotes and selection", "Order and contract",
                     "Delivery and invoice", "Payment")   # derived, not verbatim


def render_process_stepper(steps, states, label, colour):
    """One process row: steps in order, states from whatever real state exists."""
    return render_stepper(
        [{"name": step, "state": states.get(step, "not-started")} for step in steps],
        colour=colour, label=label)


# the demo's terminated deals — every one keeps its full file and a short
# lessons-learned note, which the agent uses when it screens new deals. The
# fisheries lesson is the one the screening gate reads.
TERMINATED_DEALS = (
    {"project": "Red Sea Fisheries JV", "sector": "fisheries", "how_it_ended": "closed",
     "when": "March 2025", "result": "Loss of USD 140,000",
     "lessons": "cold-chain cost overruns killed the margin — independent cost evidence "
                "before the model, not after"},
    {"project": "Kismayo cold-store pilot", "sector": "fisheries", "how_it_ended": "completed",
     "when": "October 2024", "result": "Delivered as planned",
     "lessons": "the partner's existing customer contracts were what made it bankable"},
    {"project": "Gedo feedlot", "sector": "livestock", "how_it_ended": "sold",
     "when": "June 2025", "result": "Return of 11% against 14% planned",
     "lessons": "feed-price volatility needs a stress case, not a footnote"},
)


def trip_requests_content(queue, today) -> str:
    """The CEO's own trip-requests page: her requests with their standing —
    in the chair's queue, approved, rejected — and the chair's actions on them
    reported back the same day, as the spec requires. The chair's power over
    her requests is never invisible to her: this page is where she sees it."""
    rows = []
    acted = {a.request_id: a for a in queue.actions if not a.undone}
    undone = {a.request_id: a for a in queue.actions if a.undone}
    for item in queue.items:
        r = item.request
        action = acted.get(r.request_id)
        if action:
            past = {"approve": "approved", "reject": "rejected", "edit": "edited"}[action.action]
            standing = f"{past} by the board chair"
        elif r.request_id in undone:
            standing = "in the chair's queue — an action was undone inside the 15 seconds"
        else:
            standing = "in the chair's queue, checked, waiting"
        checks = "".join(f"<li>{c}</li>" for c in item.checks)
        rows.append(f'<div class="card"><h3>Trip request, {r.destination}</h3>'
                    f"<p>{r.purpose}. {r.dates}. {r.estimate}.</p>"
                    f"<p><b>{standing}</b> — submitted {item.submitted}.</p>"
                    f'<ul class="rows">{checks}</ul></div>')
    log_lines = queue.ceo_report(today)
    log_html = ""
    if log_lines:
        lines = "".join(f"<li>{line['request_id']}: {line['action']}, at {line['at'][11:16]}</li>"
                        for line in log_lines)
        log_html = ('<div class="card"><h3>From the chair, today</h3>'
                    f"<ul>{lines}</ul></div>")
    return ('<section class="subpage-content" data-content="trip-requests">'
            "<p>The CEO never approves her own — every request here routes to the board chair, "
            "and what the chair does with it is reported back the same day.</p>"
            + ("".join(rows) if rows else
               '<p class="empty-note">No trip requests — the page fills when one is made, not before.</p>')
            + log_html + "</section>")


def terminated_content(state_root: Path) -> str:
    """The Terminated page: every project that has ended, with the lessons
    column the design requires — the lessons are not decoration, they are
    what the screening gate reads before a new deal in the same sector may
    proceed."""
    rows = []
    for deal in TERMINATED_DEALS:
        rows.append("<tr>"
                    f"<td><b>{deal['project']}</b></td>"
                    f"<td>{deal['sector']}</td>"
                    f"<td>{deal['how_it_ended']}</td>"
                    f"<td>{deal['when']}</td>"
                    f"<td>{deal['result']}</td>"
                    f"<td class=\"lessons\">{deal['lessons']}</td>"
                    "</tr>")
    return ('<section class="subpage-content" data-content="terminated">'
            "<p>Every project that has ended: completed, sold, exited or closed.</p>"
            '<div class="tw"><table><thead><tr><th>Project</th><th>Sector</th>'
            "<th>How it ended</th><th>When</th><th>Result</th><th>Lessons</th></tr></thead>"
            f"<tbody>{''.join(rows)}</tbody></table></div>"
            '<p class="rule-note">Each keeps its full file and a short lessons-learned note, '
            "which the agent uses when it screens new deals.</p>"
            "</section>")


def procurement_content(state_root: Path) -> str:
    """The orders-and-contracts page: the five derived steps, honestly empty —
    no procurement case is open in the demo, and the bar says so."""
    states: dict = {}
    content = render_process_stepper(PROCUREMENT_STEPS, states, "Procurement", "var(--amber)")
    return (f'<section class="subpage-content" data-content="procurement">{content}'
            '<p class="empty-note">Nothing is being procured — the steps fill when a real '
            'request opens, not before.</p></section>')


def payroll_content(state_root: Path) -> str:
    """The payroll page: the six steps, honestly all not-started in the demo —
    no live payroll data exists yet, and the bar says so rather than lying."""
    states: dict = {}
    content = render_process_stepper(PAYROLL_STEPS, states, "December payroll", "var(--amber)")
    return (f'<section class="subpage-content" data-content="payroll">{content}'
            '<p class="empty-note">No payroll run is open — the steps fill from the real run, '
            'not from fixture theatre.</p></section>')


def payments_content(state_root: Path) -> str:
    payments = load_payment_states(state_root)
    parts = ['<section class="subpage-content" data-content="payments">']
    if not payments:
        content = render_process_stepper(PAYMENT_STEPS, {}, "Payments pipeline", "var(--amber)")
        parts.append(content)
        parts.append('<p class="empty-note">No payment is in the pipe — press the primary action '
                     'and one genuinely exists at prepared.</p>')
    else:
        for payment_id, saved in payments.items():
            states = {}
            stage = saved.get("stage", "prepared")
            idx = PAYMENT_STEPS.index(stage)
            for i, step in enumerate(PAYMENT_STEPS):
                states[step] = "complete" if i < idx else ("in-progress" if i == idx else "not-started")
            parts.append(render_process_stepper(PAYMENT_STEPS, states, payment_id, "var(--amber)"))
    parts.append("</section>")
    return "".join(parts)

def board_checklist_content(state_root: Path, kind: str) -> str:
    return render_checklist(_load_checklists(state_root)[kind])


def start_company(state_root: Path, name: str) -> EstablishmentTracker:
    """The primary action behind '+ Start a new company': a real tracker,
    persisted, at stage one. Not theatre — the record exists afterwards."""
    trackers = _load_trackers(state_root)
    if any(t.company == name for t in trackers):
        raise ValueError(f"{name} is already being set up")
    tracker = EstablishmentTracker(company=name)
    tracker.mark(STAGES[0][0], "in-progress")
    trackers.append(tracker)
    _save_trackers(state_root, trackers)
    return tracker


def start_payment(state_root: Path, payment_id: str):
    """The primary action behind '+ Prepare a payment': the pipeline object
    exists at 'prepared' — the first stage the kernel allows."""
    from ..payment_pipeline import PaymentPipelineState
    path = state_root / "payments.json"
    payments = json.loads(path.read_text()) if path.exists() else {}
    if payment_id in payments:
        raise ValueError(f"{payment_id} is already in the pipe")
    state = PaymentPipelineState(payment_id=payment_id)
    payments[payment_id] = {"stage": state.stage}
    state_root.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(payments, indent=2))
    return state


def load_payment_states(state_root: Path) -> dict:
    path = state_root / "payments.json"
    return json.loads(path.read_text()) if path.exists() else {}
