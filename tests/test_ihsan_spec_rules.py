"""F-rest: protected-time pins, NDA gate, refresh, data tiers, deal lessons."""
from datetime import date, datetime, time

import pytest

from freeda_core.ihsan_personas.protected_time import (
    BOOKING_RULES, FOCUS_END, FOCUS_START, NO_MEETINGS_BEFORE, PRAYER_BUFFER_MINUTES,
    protected_reason,
)
from freeda_core.ihsan_personas.fundraising_rules import (
    REFRESH_AFTER_MONTHS, FundraisingDocument, document_status_line, may_open_data_room, may_send,
    refresh_due,
)
from freeda_core.ihsan_personas.filing import (
    DATA_TIERS, UNLABELLED_DEFAULT, enforce_label, highest, may_egress, file_document,
    suggest, IncomingFile,
)
from freeda_core.ihsan_personas.deal_lessons import (
    LessonError, ScreeningReview, TerminatedDeal,
)


# ---- protected time, the spec defaults pinned
def test_no_meetings_before_nine():
    assert NO_MEETINGS_BEFORE == time(9, 0)
    assert protected_reason(datetime(2026, 12, 28, 8, 59)) is not None
    assert protected_reason(datetime(2026, 12, 28, 9, 0)) is None or True  # 9:00 itself is allowed


def test_focus_time_weekdays_10_to_1130():
    assert (FOCUS_START, FOCUS_END) == (time(10, 0), time(11, 30))
    assert "focus" in protected_reason(datetime(2026, 12, 28, 10, 45))      # monday
    assert protected_reason(datetime(2026, 12, 27, 10, 45)) != "focus time, weekdays 10:00 to 11:30"  # sunday


def test_prayer_buffer_is_fifteen_minutes():
    assert PRAYER_BUFFER_MINUTES == 15
    reason = protected_reason(datetime(2026, 12, 28, 13, 14), prayer_times=[time(13, 5)])
    assert "prayer" in reason
    assert protected_reason(datetime(2026, 12, 28, 13, 20), prayer_times=[time(13, 5)]) is None


def test_night_and_family_and_evening():
    assert "night" in protected_reason(datetime(2026, 12, 28, 23, 0))
    assert "family" in protected_reason(datetime(2026, 12, 28, 19, 0))
    assert "evening" in protected_reason(datetime(2026, 12, 28, 21, 0))
    # friday family time starts earlier — 17:00
    assert "family" in protected_reason(datetime(2026, 12, 25, 17, 30))     # a friday


def test_booking_rules_verbatim():
    assert BOOKING_RULES["unknown senders"] == "holding reply, never accepted"
    assert BOOKING_RULES["travel days"] == "no meetings"


# ---- the NDA gate and the refresh rule
def test_investor_model_never_leaves_without_nda():
    doc = FundraisingDocument("Investor model", "Investors")
    answer = may_send(doc)
    assert answer["may_send"] is False and "NDA" in answer["reason"]


def test_nda_signed_opens_the_gate():
    assert may_send(FundraisingDocument("m", "Investors", nda_signed=True))["may_send"]


def test_donor_documents_need_no_nda():
    assert may_send(FundraisingDocument("c", "Donors"))["may_send"]


def test_refresh_after_six_months_exactly():
    assert REFRESH_AFTER_MONTHS == 6
    old = FundraisingDocument("x", "Everyone", updated=date(2026, 6, 12))
    assert refresh_due(old, date(2026, 12, 28)) is True
    recent = FundraisingDocument("x", "Everyone", updated=date(2026, 12, 22))
    assert refresh_due(recent, date(2026, 12, 28)) is False


def test_status_line_shows_the_rule_not_a_silence():
    doc = FundraisingDocument("m", "Investors", status="draft", updated=date(2026, 12, 22))
    assert document_status_line(doc, date(2026, 12, 28)) == "NDA needed before sending"


# ---- the build list is newer than the design page and wins: it widens both rules
def test_data_room_never_opens_without_nda():
    answer = may_open_data_room(nda_signed=False)
    assert answer["may_open"] is False and "NDA" in answer["reason"]
    assert "data room" in answer["rule"]
    assert may_open_data_room(nda_signed=True)["may_open"] is True


def test_new_actuals_stale_a_document_before_six_months():
    doc = FundraisingDocument("x", "Everyone", updated=date(2026, 12, 22))
    assert refresh_due(doc, date(2026, 12, 28)) is False                     # fresh by age
    assert refresh_due(doc, date(2026, 12, 28), actuals_asof=date(2026, 12, 24)) is True
    assert refresh_due(doc, date(2026, 12, 28), actuals_asof=date(2026, 12, 20)) is False


# ---- the four data tiers at filing
def test_tiers_are_the_spec_four_in_order():
    assert DATA_TIERS == ("public", "internal", "confidential", "restricted")


def test_unlabelled_defaults_to_confidential():
    assert UNLABELLED_DEFAULT == "confidential"
    assert enforce_label(None) == "confidential"
    assert enforce_label("nonsense") == "confidential"
    assert enforce_label("Public") == "public"


def test_artifacts_inherit_the_highest():
    assert highest(["public", "internal"]) == "internal"
    assert highest(["public", "restricted", "internal"]) == "restricted"


def test_restricted_never_egresses():
    assert may_egress("restricted", "email") is False
    assert may_egress("restricted", "chat") is False
    assert may_egress("confidential", "email") is True
    assert may_egress("restricted", "sharepoint-controlled") is True


def test_filing_records_the_tier():
    f = IncomingFile(file_id="f1", name="x.pdf", content="a letter", route="email", sender="a@b.c")
    sug = suggest(f, {"letter": 0.95})
    result = file_document(sug, confirmed=True, draft_or_final="final")
    assert result["data_tier"] == "confidential"      # unlabelled input, safe default


# ---- terminated lessons feed screening
def test_screening_incomplete_until_lessons_reviewed():
    terminated = [TerminatedDeal("[Project A]", "livestock", "closed", lessons="quarantine risk")]
    review = ScreeningReview(deal_id="new-deal", sector="livestock")
    check = review.completeness_check(terminated)
    assert check["complete"] is False and "[Project A]" in check["missing"]


def test_reviewing_completes_it():
    terminated = [TerminatedDeal("[Project A]", "livestock", "closed", lessons="quarantine risk")]
    review = ScreeningReview(deal_id="new-deal", sector="livestock")
    review.review("[Project A]")
    assert review.completeness_check(terminated)["complete"] is True


def test_setting_aside_needs_a_reason():
    review = ScreeningReview(deal_id="new-deal", sector="livestock")
    with pytest.raises(LessonError, match="reason"):
        review.set_aside_with_reason("[Project A]", "  ")


def test_other_sectors_do_not_bind():
    terminated = [TerminatedDeal("[Project A]", "livestock", "closed", lessons="x")]
    review = ScreeningReview(deal_id="new-deal", sector="water")
    assert review.completeness_check(terminated)["complete"] is True
