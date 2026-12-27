"""freeda.preferences.json: seeded defaults, merge, round-trip and bad files."""
from __future__ import annotations

import json
from pathlib import Path

from freeda_app.runtime import preferences


def _point(monkeypatch, tmp_path) -> Path:
    path = tmp_path / "freeda.preferences.json"
    monkeypatch.setenv("FREEDA_PREFERENCES", str(path))
    return path


def test_missing_file_returns_seeded_defaults(monkeypatch, tmp_path):
    _point(monkeypatch, tmp_path)
    data = preferences.load()
    assert data["location"]["name"] == "Nairobi"
    assert data["news_topics"] == ["technology", "business"]


def test_default_path_is_in_the_project_folder():
    assert preferences.DEFAULT_PATH.name == "freeda.preferences.json"
    assert preferences.DEFAULT_PATH.parent == Path(__file__).resolve().parents[1]


def test_save_then_load_round_trips_and_fills_gaps(monkeypatch, tmp_path):
    path = _point(monkeypatch, tmp_path)
    preferences.save({"location": {"name": "Mombasa"}})
    data = preferences.load()
    assert data["location"]["name"] == "Mombasa"
    assert data["location"]["lat"] == -1.2921  # untouched default stays
    assert json.loads(path.read_text())["location"]["name"] == "Mombasa"


def test_update_merges_without_dropping_keys(monkeypatch, tmp_path):
    _point(monkeypatch, tmp_path)
    preferences.update(news_topics=["sports"])
    data = preferences.load()
    assert data["news_topics"] == ["sports"]
    assert data["location"]["name"] == "Nairobi"


def test_bad_file_falls_back_to_defaults(monkeypatch, tmp_path):
    path = _point(monkeypatch, tmp_path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("{not json", encoding="utf-8")
    assert preferences.location()["name"] == "Nairobi"


def test_helpers_read_typed_values(monkeypatch, tmp_path):
    _point(monkeypatch, tmp_path)
    assert preferences.location()["lat"] == -1.2921
    assert preferences.news_topics() == ["technology", "business"]
