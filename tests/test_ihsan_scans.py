"""Ihsan demo: scan records, their JSON slot and the demo inbox ids."""
from __future__ import annotations

import workspace

from freeda_core.ihsan_demo import home as home_mod
from freeda_core.ihsan_demo import fixtures, read_audit, reset, scans


def test_build_scans_marks_the_fraud_email():
    data = scans.build_scans(fixtures.INBOX)
    rec = data["scans"]["mail-5"]
    assert rec["bucket"] == "possible_fraud"
    assert rec["label"] == "Restricted"
    assert rec["injection"]
    assert rec["status"] == "awaiting you"
    assert any(check["status"] == "fail" for check in rec["checks"])
    assert [step["name"] for step in rec["progress"]][0] == "scanned"


def test_build_scans_links_the_deal_and_register():
    data = scans.build_scans(fixtures.INBOX, [fixtures.DEAL])
    assert data["scans"]["mail-2"]["links"]["deal"] == "deal-cold-storage"
    row = data["deals"][0]
    assert row["id"] == "deal-cold-storage"
    assert row["recommendation"] == "Park until the missing items are verified"


def test_build_scans_does_not_append_audit(freeda_home):
    reset()
    before = len(read_audit())
    scans.build_scans(fixtures.INBOX)
    assert len(read_audit()) == before


def test_reset_writes_scans_json(freeda_home):
    reset()
    data = fixtures.load("scans")
    assert isinstance(data, dict) and data["scans"]["mail-5"]["bucket"] == "possible_fraud"


def test_inbox_rows_carry_mail_ids(freeda_home):
    reset()
    rows = home_mod.inbox_rows()
    assert 'data-mail-id="mail-5"' in rows
    assert "URGENT: supplier payment details changed" in rows


def test_home_html_emits_scans_when_demo_on(monkeypatch, freeda_home):
    monkeypatch.delenv("FREEDA_IHSAN_DEMO_LIVE", raising=False)
    monkeypatch.setenv("FREEDA_IHSAN_DEMO", "1")
    reset()
    page = workspace.WorkspaceApi().home_html()
    assert '"mail-5"' in page                 # the scan records reached the slot
    assert 'data-mail-id="mail-5"' in page     # the demo inbox rows carry ids
    assert "IHSAN_SCANS_START" not in page     # the marker was replaced


def test_home_html_off_keeps_the_static_inbox(monkeypatch, freeda_home):
    monkeypatch.delenv("FREEDA_IHSAN_DEMO", raising=False)
    page = workspace.WorkspaceApi().home_html()
    assert "IHSAN_SCANS_START" not in page
    assert "data-mail-id=" not in page
    assert "Product Design Sync" in page       # the static design rows remain


def test_scans_json_escapes_script_breaks(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_IHSAN_DEMO", "1")
    monkeypatch.setattr(
        scans, "current",
        lambda: {"scans": {"x": {"body": "</script><!--"}}, "deals": []})
    body = workspace._ihsan_scans_body()
    assert "</script>" not in body and "<!--" not in body
    assert "\\u003c/script>" in body