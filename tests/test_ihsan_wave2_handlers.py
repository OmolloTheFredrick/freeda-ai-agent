"""The wave-2 handler batch: EA tail + the IC report — tested directly, as wave-1."""
from freeda_core.ihsan_personas.workflow_wave2 import (
    communications_handler, contacts_handler, ic_report_handler, meeting_recording_handler,
    translation_handler, travel_logistics_handler,
)


def test_translation_flags_uncertainty():
    result = translation_handler({"text": "shirkadda", "direction": "somali-to-english",
                                  "uncertain spans": ["shirkadda"]}, {})
    draft = result["outputs"][0]
    assert draft["uncertain"][0]["note"].startswith("uncertain")
    assert "draft" in draft["name"]


def test_travel_never_schedules_on_travel_days():
    trip = {"travel days": ["2027-01-05"], "meetings": [{"what": "site visit", "day": "2027-01-05"}],
            "bookings needed": [{"what": "flights"}]}
    result = travel_logistics_handler({"trip": trip}, {})
    assert result["outputs"][0]["violations"]
    assert result["outputs"][1]["status"].startswith("draft")


def test_contacts_never_guesses():
    result = contacts_handler({"query": "phone for the minister",
                               "record": {"organisation": "ministry"}}, {})
    answer = result["outputs"][0]
    assert "phone" in answer["missing"]
    assert "phone" not in answer["known"]


def test_minutes_require_consent():
    no_consent = meeting_recording_handler({"consent given": False, "transcript lines": ["line"]}, {})
    assert no_consent["outputs"][1]["lines_captured"] == 0
    consent = meeting_recording_handler({"consent given": True, "transcript lines": ["line"]}, {})
    assert consent["outputs"][1]["lines_captured"] == 1


def test_communications_are_drafts_in_plain_voice_until_confirmed():
    result = communications_handler({"pieces": [{"ref": "donor-update", "audience": "donor"}],
                                     "voice guide confirmed": False}, {})
    draft = result["outputs"][0]["drafts"][0]
    assert draft["voice"].startswith("plain")
    assert draft["status"] == "draft — never sent here"


def test_ic_report_names_unsourced_figures():
    figures = [{"label": "pipeline value", "value": 5_000_000}]
    result = ic_report_handler({"figures": figures, "stalled deals": []}, {})
    assert result["outputs"][0]["unsourced_figures"]
    assert result["escalations"][0]["code"] == "unsourced-figures-in-ic-report"
    clean = ic_report_handler({"figures": [{"label": "x", "value": 1, "source": "r", "date": "d"}]}, {})
    assert clean["escalations"] == []


def test_handlers_are_registered_in_the_runner(tmp_path):
    from freeda_core.ihsan_personas.runner import PrototypeContext
    ctx = PrototypeContext.build(tmp_path)
    for skill in ("ea.translation", "ea.travel-logistics", "ea.contacts-relationships",
                  "ea.meeting-recording-minutes", "ea.communications",
                  "ia.investment-committee-report"):
        assert skill in ctx.engine.handlers
