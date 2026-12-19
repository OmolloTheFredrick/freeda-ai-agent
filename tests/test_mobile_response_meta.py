"""Mobile history keeps response provenance and derives a safe throughput estimate."""
from __future__ import annotations

from freeda_app.bridges import mobile_bridge
from freeda_app.runtime import response_feedback


def test_mobile_history_metrics_attach_saved_tps(monkeypatch):
    monkeypatch.setattr("freeda_app.runtime.live_turn.session_for", lambda mode, client: "session-a")
    monkeypatch.setattr("freeda_app.runtime.usage_metrics.turns", lambda: [
        {"sid": "session-a", "ts": 120.0, "tps": 24.5, "est": False},
        {"sid": "other", "ts": 120.0, "tps": 999.0, "est": False},
    ])
    rows = [
        {"role": "user", "_ts": 100.0},
        {"role": "assistant", "text": "A reply", "_ts": 120.0},
    ]

    mobile_bridge._attach_mobile_turn_metrics(rows, "chat")

    assert rows[1]["_mobile_turn_meta"] == {
        "response_at": 120.0, "tps": 24.5, "tps_estimated": False,
        "model": "",
    }


def test_mobile_history_turn_metrics_without_usage_are_estimated(monkeypatch):
    monkeypatch.setattr("freeda_app.runtime.live_turn.session_for", lambda mode, client: "session-a")
    monkeypatch.setattr("freeda_app.runtime.usage_metrics.turns", lambda: [])
    rows = [
        {"role": "user", "_ts": 100.0},
        {"role": "assistant", "text": "A reply with enough text to estimate", "_ts": 120.0},
    ]

    mobile_bridge._attach_mobile_turn_metrics(rows, "chat")

    meta = rows[1]["_mobile_turn_meta"]
    assert meta["response_at"] == 120.0
    assert meta["tps"] > 0
    assert meta["tps_estimated"] is True


def test_history_turn_includes_tps_and_response_time():
    turn = mobile_bridge._history_turn({
        "role": "assistant", "content": "A reply", "ts": 120.0,
        "_mobile_turn_meta": {"response_at": 121.0, "tps": 12.2, "tps_estimated": True},
    }, "chat")

    assert turn["ts"] == 120.0
    assert turn["response_at"] == 121.0
    assert turn["tps"] == 12.2
    assert turn["tps_estimated"] is True


def test_feedback_storage_is_content_free_and_retrievable(monkeypatch, tmp_path):
    monkeypatch.setattr(response_feedback, "FEEDBACK_PATH", tmp_path / "feedback.jsonl")

    saved = response_feedback.save("session-a:chat:120:abc", "up",
                                   session="session-a", mode="chat", model="provider/model")

    assert saved["rating"] == "up"
    assert response_feedback.get_many([saved["feedback_id"]]) == {saved["feedback_id"]: "up"}
    stored = (tmp_path / "feedback.jsonl").read_text()
    assert "A reply" not in stored
    assert "prompt" not in stored
