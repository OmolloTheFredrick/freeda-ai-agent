"""The cadence driver: schedules as executed time."""
from datetime import date

from freeda_core.ihsan_personas.cadence import due_on


def test_every_day_fires_the_heartbeat():
    jobs = due_on(date(2027, 1, 6))
    kinds = {j.job for j in jobs}
    assert "morning-scan" in kinds and "daily-briefing" in kinds


def test_monday_fires_the_pipeline_report():
    monday = date(2027, 1, 4)
    assert monday.weekday() == 0
    assert any(j.job == "weekly-pipeline-report" for j in due_on(monday))
    tuesday = date(2027, 1, 5)
    assert not any(j.job == "weekly-pipeline-report" for j in due_on(tuesday))


def test_quarterly_access_review_fires_on_quarter_starts():
    assert any(j.job == "quarterly-access-review" for j in due_on(date(2027, 4, 1)))
    assert not any(j.job == "quarterly-access-review" for j in due_on(date(2027, 4, 2)))
    assert not any(j.job == "quarterly-access-review" for j in due_on(date(2027, 5, 1)))


def test_private_comments_deleted_exactly_thirty_days_after():
    anchors = {"meetings with private comments": [{"title": "board", "date": "2026-12-01"}]}
    day30 = date(2026, 12, 31)
    assert any(j.job == "delete-private-comments" for j in due_on(day30, anchors=anchors))
    day29 = date(2026, 12, 30)
    assert not any(j.job == "delete-private-comments" for j in due_on(day29, anchors=anchors))


def test_receipt_chases_fire_on_their_exact_days():
    anchors = {"trips": [{"what": "Nairobi", "end": "2027-01-01", "receipts missing": True}]}
    for offset, day in ((3, date(2027, 1, 4)), (7, date(2027, 1, 8)), (12, date(2027, 1, 13))):
        assert any(j.job == "chase-receipts" for j in due_on(day, anchors=anchors)), offset
    assert not any(j.job == "chase-receipts" for j in due_on(date(2027, 1, 5), anchors=anchors))
    filed = {"trips": [{"what": "Nairobi", "end": "2027-01-01", "receipts missing": False}]}
    assert not any(j.job == "chase-receipts" for j in due_on(date(2027, 1, 4), anchors=filed))


def test_board_papers_go_critical_a_fortnight_out():
    anchors = {"board meetings": [{"date": "2027-02-15", "papers missing": True}]}
    assert any(j.job == "board-paper-critical" for j in due_on(date(2027, 2, 1), anchors=anchors))
    complete = {"board meetings": [{"date": "2027-02-15", "papers missing": False}]}
    assert not any(j.job == "board-paper-critical" for j in due_on(date(2027, 2, 1), anchors=complete))
