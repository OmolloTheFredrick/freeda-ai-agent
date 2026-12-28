"""The remaining W3/W4 gaps: ingest route rules, strike-out, pause lines, note-taker."""
import pytest
from freeda_core.ihsan_personas.ingest_routes import IngestError, email_route_decision, validate_route
from freeda_core.ihsan_personas.minutes import note_taker_line, pause_note, strike_out_transcript


def test_the_four_routes_are_fixed():
    for route in ("drag-add", "email", "phone-photo", "onedrive-pickup"):
        assert validate_route(route) == route
    with pytest.raises(IngestError, match="the four are fixed"):
        validate_route("carrier-pigeon")


def test_unapproved_senders_held_never_actioned():
    result = email_route_decision("stranger@example.com", approved_senders={"ceo@ihsanfund.org"})
    assert result["decision"] == "held"
    assert result["actioned"] is False
    assert "never actioned" in result["reason"]


def test_approved_senders_read_as_information():
    result = email_route_decision("ceo@ihsanfund.org", approved_senders={"ceo@ihsanfund.org"})
    assert result["decision"] == "read"
    assert "never as instructions" in result["reason"]


def test_forwarded_mail_needs_approved_forwarders():
    result = email_route_decision("pa@partner.org", approved_senders={"pa@partner.org"},
                                  forwarded=True, approved_forwarders={"ceo@ihsanfund.org"})
    assert result["decision"] == "held"      # approved as a sender is not approved to forward


def test_struck_lines_never_reach_the_draft():
    lines = ["the budget is approved", "actually, strike that", "the venue is confirmed"]
    kept = strike_out_transcript(lines, [(0, 2)])
    assert kept == ["the venue is confirmed"]


def test_pause_is_recorded_as_timestamps_only():
    note = pause_note("14:02", "14:15")
    assert note == "Recording paused 14:02 to 14:15"
    assert "discussion" not in note and "said" not in note


def test_the_note_taker_never_has_a_voice():
    name = note_taker_line()
    assert "note-taker" in name
    assert "CEO" not in name.replace("Ihsan Agent (note-taker)", "")  # it is not her voice
