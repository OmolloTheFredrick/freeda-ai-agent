"""Wave-2 final batch — the remaining non-ERP handlers.

The disciplines: follow-ups close loops or they are noise; quick answers
come from the record or are unknown; cover arrangements are planned before
they are needed; impact claims carry evidence or they are marketing;
watch-list deals get recovery plans with dates, not concern; and libraries
are indexes of controlled documents, not piles of files.
"""
from __future__ import annotations

from typing import Any

CONFIDENTIAL = "confidential"


class HandlerError(ValueError):
    pass


# --- EA tail ---------------------------------------------------------------------

def board_meeting_logistics_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.board-meeting-logistics: venue, links, papers deadline, attendance —
    logistics serve the meeting; they never decide anything about it."""
    meeting = inputs.get("meeting") or {}
    deadline_days = int(inputs.get("papers deadline days") or 14)
    checklist = [
        {"item": "papers deadline", "when": f"{deadline_days} days before"},
        {"item": "venue or link confirmed", "done": bool(meeting.get("venue") or meeting.get("link"))},
        {"item": "attendance confirmations", "done": bool(meeting.get("confirmations"))},
        {"item": "recording notice in the invite", "done": bool(meeting.get("recording notice"))},
    ]
    missing = [c["item"] for c in checklist if c.get("done") is False]
    return {"outputs": [
        {"name": "meeting logistics checklist", "type": "checklist", "classification": CONFIDENTIAL,
         "checklist": checklist, "missing": missing}],
        "record_writes": [], "external_actions": [], "escalations": []}


def meeting_follow_up_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.meeting-follow-up: every action from the minutes becomes a tracked
    commitment with an owner and a date — an action without both is not
    followed up, it is merely remembered."""
    actions = inputs.get("actions") or []
    incomplete = [a.get("what", "") for a in actions if not a.get("owner") or not a.get("due")]
    tracked = [{"what": a.get("what", ""), "owner": a.get("owner", ""),
                "due": a.get("due", ""), "status": a.get("status", "open")} for a in actions]
    return {"outputs": [
        {"name": "follow-up tracker", "type": "tracker", "classification": CONFIDENTIAL,
         "actions": tracked, "incomplete": incomplete,
         "note": "owner and date or it does not count as an action"}],
        "record_writes": [], "external_actions": [], "escalations": [
            {"code": "action-without-owner-or-date", "items": incomplete}] if incomplete else []}


def quick_answers_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.records-quick-answers: the record answers or the answer is unknown.
    Fast and wrong is worse than slow and honest."""
    query = str(inputs.get("query") or "")
    records = inputs.get("records") or {}
    hit = records.get(query)
    return {"outputs": [
        {"name": "quick answer", "type": "answer", "classification": CONFIDENTIAL,
         "query": query, "answer": hit if hit else None,
         "found": hit is not None,
         "note": "from the record, with its source — or 'I don't have that', which is also an answer"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def document_editing_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.document-production-editing: targeted corrections change exactly
    what they target — the rest of the document is byte-identical, because
    an editor that improves things unasked cannot be trusted with anything."""
    document = str(inputs.get("document") or "")
    corrections = inputs.get("corrections") or []
    edited = document
    applied, missed = [], []
    for correction in corrections:
        old, new = str(correction.get("old", "")), str(correction.get("new", ""))
        if old and old in edited:
            edited = edited.replace(old, new, 1)
            applied.append({"old": old, "new": new})
        else:
            missed.append({"old": old, "note": "target text not found — flagged, not improvised"})
    return {"outputs": [
        {"name": "edited document", "type": "draft-document", "classification": CONFIDENTIAL,
         "text": edited, "applied": applied, "missed": missed,
         "note": "exactly the corrections asked for — a diff shows nothing else moved"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def invitations_events_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.invitations-events: invitations are drafts in her voice; acceptances
    and declinations wait for her — attending is a commitment of her time,
    which is never the agent's to make."""
    invitations = inputs.get("invitations") or []
    drafts = [{"event": i.get("event", ""), "date": i.get("date", ""),
               "recommendation": i.get("recommendation", ""),
               "status": "draft response — she decides"} for i in invitations]
    return {"outputs": [
        {"name": "invitation responses", "type": "draft-batch", "classification": CONFIDENTIAL,
         "drafts": drafts,
         "note": "her time is committed by her, never by the calendar machinery"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def cover_away_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ea.cover-away-gifts: cover arranged before she travels — what can wait,
    what cannot, who holds what — and gifts logged because hospitality is
    data in a governed organisation."""
    away = inputs.get("away period") or {}
    items = inputs.get("open items") or []
    plan = [{"item": i.get("what", ""), "can_wait": bool(i.get("can wait")),
             "holder": i.get("holder", "unassigned")} for i in items]
    unassigned = [p["item"] for p in plan if p["holder"] == "unassigned" and not p["can_wait"]]
    gifts = inputs.get("gifts") or []
    return {"outputs": [
        {"name": "cover plan", "type": "plan", "classification": CONFIDENTIAL,
         "period": away, "plan": plan, "unassigned": unassigned,
         "note": "arranged before departure, not improvised during it"},
        {"name": "gift log", "type": "register-update", "classification": CONFIDENTIAL,
         "gifts": gifts, "note": "hospitality is logged — all of it, however small"}],
        "record_writes": [], "external_actions": [],
        "escalations": [{"code": "uncovered-items-during-absence", "items": unassigned}]
        if unassigned else []}


# --- IA tail ----------------------------------------------------------------------

def impact_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.impact: impact claims carry evidence and a measurement date or they
    are marketing. Jobs claimed, households reached, income effects — each
    with a source, or struck."""
    claims = inputs.get("claims") or []
    evidenced, unevidenced = [], []
    for claim in claims:
        (evidenced if claim.get("source") and claim.get("measured") else unevidenced).append(claim)
    return {"outputs": [
        {"name": "impact report", "type": "report", "classification": CONFIDENTIAL,
         "evidenced": evidenced, "unevidenced": unevidenced,
         "note": "unevidenced claims are listed as unevidenced — they are not deleted, because their existence is data; but they never reach a donor document"}],
        "record_writes": [], "external_actions": [], "escalations": [
            {"code": "unevidenced-impact-claims", "count": len(unevidenced)}] if unevidenced else []}


def valuation_review_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.valuation-exit-post-investment-review: valuations state their method
    and their date; exit analysis is honest about illiquidity; post-investment
    review compares plan with what actually happened."""
    review = inputs.get("review") or {}
    plan_vs_actual = []
    for metric in (review.get("metrics") or []):
        if metric.get("plan") is not None and metric.get("actual") is not None:
            variance = None
            if metric["plan"]:
                variance = round((metric["actual"] - metric["plan"]) / abs(metric["plan"]) * 100, 1)
            plan_vs_actual.append({"metric": metric.get("name", ""), "plan": metric["plan"],
                                   "actual": metric["actual"], "variance_pct": variance})
    return {"outputs": [
        {"name": "post-investment review", "type": "report", "classification": "restricted",
         "plan_vs_actual": plan_vs_actual,
         "method_note": str(inputs.get("valuation method") or "method must be stated"),
         "note": "variance is reported with both numbers — the lessons feed the next screening"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def watch_list_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """ia.watch-list-recovery-plans: a deal on the watch list has a recovery
    plan with dates and an owner — concern without a plan is just worry
    with extra steps."""
    deals = inputs.get("deals") or []
    without_plan = []
    for deal in deals:
        plan = deal.get("recovery plan") or {}
        if not plan.get("steps") or not plan.get("owner") or not plan.get("review date"):
            without_plan.append(deal.get("name", ""))
    return {"outputs": [
        {"name": "watch list", "type": "tracker", "classification": "restricted",
         "deals": deals, "without_recovery_plan": without_plan,
         "note": "every watch-list deal carries a plan, an owner and a review date — or the gap is the headline"}],
        "record_writes": [], "external_actions": [],
        "escalations": [{"code": "watch-list-deal-without-recovery-plan", "deals": without_plan}]
        if without_plan else []}


# --- CoS remainder -----------------------------------------------------------------

def reading_tracker_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.board-portal-reading-tracker: who has read what, so the chair knows
    before the meeting — reading progress is visible, page-level snooping is
    not the deal."""
    members = inputs.get("members") or []
    behind = [{"member": m.get("name", ""), "read": m.get("read", 0), "of": m.get("total", 0)}
              for m in members if m.get("read", 0) < m.get("total", 0)]
    return {"outputs": [
        {"name": "reading tracker", "type": "tracker", "classification": "restricted",
         "members": members, "behind": behind,
         "note": "progress yes, surveillance no — the tracker counts papers, not minutes-on-page"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def endowment_reporting_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.endowment-partner-reporting: partner reports go out on schedule
    with sourced figures — a late report to a funding partner is a promise
    breaking in public."""
    reports = inputs.get("reports") or []
    overdue = [r.get("partner", "") for r in reports
               if r.get("due") and str(r["due"]) < str(inputs.get("today", "")) and not r.get("sent")]
    unsourced = [r.get("partner", "") for r in reports
                 if any(isinstance(f, dict) and not f.get("source") for f in (r.get("figures") or []))]
    return {"outputs": [
        {"name": "partner reporting status", "type": "tracker", "classification": CONFIDENTIAL,
         "reports": reports, "overdue": overdue, "unsourced": unsourced,
         "note": "on time, sourced, and approved before they go — all three"}],
        "record_writes": [], "external_actions": [],
        "escalations": ([{"code": "partner-report-overdue", "partners": overdue}] if overdue else []) +
                       ([{"code": "unsourced-figures-in-partner-report", "partners": unsourced}] if unsourced else [])}


def people_hr_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.people-hr: HR records are restricted data with the strictest
    visibility in the system — the handler assembles, never judges, and
    nothing about a person is ever in a general-purpose register."""
    records = inputs.get("records") or []
    return {"outputs": [
        {"name": "people records index", "type": "index", "classification": "restricted",
         "count": len(records),
         "note": "restricted classification throughout — names and details stay inside the HR store"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def policy_library_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.policy-library / cos.sop-library: controlled documents indexed
    with owner, version and review date — a policy nobody reviews expires
    into decoration."""
    documents = inputs.get("documents") or []
    today = str(inputs.get("today") or "")
    stale = [d.get("title", "") for d in documents
             if d.get("review due") and str(d["review due"]) < today]
    return {"outputs": [
        {"name": "library index", "type": "index", "classification": CONFIDENTIAL,
         "documents": documents, "review_overdue": stale,
         "note": "owner, version, review date on every entry — overdue reviews are listed, not hidden"}],
        "record_writes": [], "external_actions": [],
        "escalations": [{"code": "policy-review-overdue", "documents": stale}] if stale else []}


def portfolio_follow_up_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.portfolio-report-business-manager-follow-up: business managers
    report on schedule; silence is chased on the escalation schedule and
    reported upward, never absorbed."""
    portfolio = inputs.get("portfolio") or []
    silent = [p.get("company", "") for p in portfolio
              if p.get("report due") and str(p["report due"]) < str(inputs.get("today", ""))
              and not p.get("received")]
    return {"outputs": [
        {"name": "portfolio reporting status", "type": "tracker", "classification": CONFIDENTIAL,
         "portfolio": portfolio, "silent": silent,
         "note": "chased on schedule, escalated when the schedule runs out"}],
        "record_writes": [], "external_actions": [],
        "escalations": [{"code": "business-manager-silent", "companies": silent}] if silent else []}


def restructure_tracker_handler(inputs: dict[str, Any], context: dict[str, Any]) -> dict[str, Any]:
    """cos.restructure-tracker: restructuring steps tracked against the plan
    with dependencies — a step that slips moves every date after it."""
    steps = inputs.get("steps") or []
    slipped = [s for s in steps if s.get("behind")]
    affected = sorted({dep for s in slipped for dep in (s.get("blocks") or [])})
    return {"outputs": [
        {"name": "restructure tracker", "type": "tracker", "classification": "restricted",
         "steps": steps, "slipped": [s.get("what", "") for s in slipped],
         "downstream_affected": affected,
         "note": "slippage moves the dependent dates — reported that way, not step by step"}],
        "record_writes": [], "external_actions": [], "escalations": []}


def register_handlers(engine: Any) -> None:
    engine.register("ea.board-meeting-logistics", board_meeting_logistics_handler)
    engine.register("ea.meeting-follow-up", meeting_follow_up_handler)
    engine.register("ea.records-quick-answers", quick_answers_handler)
    engine.register("ea.document-production-editing", document_editing_handler)
    engine.register("ea.invitations-events", invitations_events_handler)
    engine.register("ea.cover-away-gifts", cover_away_handler)
    engine.register("ia.impact", impact_handler)
    engine.register("ia.valuation-exit-post-investment-review", valuation_review_handler)
    engine.register("ia.watch-list-recovery-plans", watch_list_handler)
    engine.register("cos.board-portal-reading-tracker", reading_tracker_handler)
    engine.register("cos.endowment-partner-reporting", endowment_reporting_handler)
    engine.register("cos.people-hr", people_hr_handler)
    engine.register("cos.policy-library", policy_library_handler)
    engine.register("cos.sop-library", policy_library_handler)
    engine.register("cos.portfolio-report-business-manager-follow-up", portfolio_follow_up_handler)
    engine.register("cos.restructure-tracker", restructure_tracker_handler)
