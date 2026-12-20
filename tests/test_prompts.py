"""The single prompt store: ``freeda.prompts.json``, read through ``prompts.py``.

Every Freeda-authored system prompt now lives in one file. These tests pin the
set of keys, the loader's behaviour (get / values / render, and the errors it
raises), and that each surface binds its prompt from the store rather than from
a hard-coded literal. They deliberately check a few stable substrings, not the
whole body, so a deliberate wording change only needs the JSON edit.
"""
from __future__ import annotations

import json

import pytest

from freeda_app.runtime import prompts


EXPECTED_KEYS = {
    # Core persona / instruction prompts.
    "assistant.desktop",
    "assistant.plain",
    "assistant.no_tools",
    "assistant.tools",
    "assistant.web_hint",
    "code.opencode",
    "code.ide",
    "terminal",
    # Session machinery.
    "session.title",
    "session.compact",
    "session.summariser",
    "mode.notes",
    # Widgets.
    "widget.news.terse",
    "widget.news.tech_terse",
    "widget.news.tech_careful",
    "music.info",
    "music.upgrade",
    "music.ask",
    # Identity blocks / notes.
    "identity.blocks",
    "identity.notes",
    # People (identity phase).
    "people.guidance",
    "people.roster",
    # Self-development (S3).
    "self.core",
    "self.digest",
    "self.propose",
    "self.narrative",
    "self.awareness",
    # Reflection (S2).
    "reflection.episode",
    "reflection.correction",
    "reflection.daily",
    # Memory blocks and extraction.
    "blocks.preamble",
    "blocks.working",
    "blocks.memory",
    "blocks.lessons",
    "blocks.situation",
    "blocks.briefing",
    "memory.extract",
    "memory.consolidate",
    "memory.contradiction",
    "skill.draft",
    "session.peek",
    # User observation (S4).
    "user.observe",
    "user.ask",
    "user.learned",
    # Research (S5).
    "research.wonder",
    "research.plan",
    "research.extract",
    "research.verify",
    "research.synthesize",
    "research.discovery",
    "subagent.researcher",
    "subagent.autonomous",
    # Media and planning.
    "youtube.map",
    "youtube.reduce",
    "planner.daily",
    "briefing.compose",
    # Code orchestration.
    "code.orchestrator",
    "code.task_brief",
    "code.review",
}


# --------------------------------------------------------------------------- the file

def test_the_file_lists_every_prompt():
    assert set(prompts.keys()) == EXPECTED_KEYS


def test_the_file_is_versioned_json():
    data = json.loads(prompts.path().read_text(encoding="utf-8"))
    assert data["version"] == 1
    assert isinstance(data["prompts"], dict)
    assert set(data["prompts"]) == EXPECTED_KEYS


def test_every_entry_has_a_description_and_content():
    data = json.loads(prompts.path().read_text(encoding="utf-8"))["prompts"]
    for key, entry in data.items():
        assert entry.get("description"), f"{key} has no description"
        text = entry.get("text")
        values = entry.get("values")
        assert bool(text) ^ bool(values), f"{key} must have exactly one of text/values"
        if values is not None:
            assert isinstance(values, dict) and values


# --------------------------------------------------------------------------- the loader

def test_get_returns_the_prompt_text():
    assert prompts.get("assistant.desktop").startswith("I am Freeda")


def test_values_returns_a_string_mapping():
    notes = prompts.values("mode.notes")
    assert isinstance(notes, dict) and notes
    assert all(isinstance(k, str) and isinstance(v, str) for k, v in notes.items())


def test_render_fills_placeholders():
    out = prompts.render("code.ide", name="demo", root="/tmp/demo")
    assert "demo" in out
    assert "/tmp/demo" in out
    assert "{" not in out, "a placeholder was left unfilled"


def test_render_survives_braces_in_the_substituted_values():
    out = prompts.render("terminal", root="/odd/{dir}/name")
    assert "/odd/{dir}/name" in out


def test_render_rejects_a_missing_placeholder():
    with pytest.raises(prompts.PromptsError):
        prompts.render("code.ide", name="demo")  # no root


def test_a_missing_key_raises_rather_than_returning_empty():
    with pytest.raises(prompts.PromptsError):
        prompts.get("does.not.exist")


def test_a_missing_file_raises(monkeypatch, tmp_path):
    monkeypatch.setenv("FREEDA_PROMPTS_FILE", str(tmp_path / "nope.json"))
    prompts.reload()
    try:
        with pytest.raises(prompts.PromptsError):
            prompts.get("assistant.desktop")
    finally:
        prompts.reload()


# --------------------------------------------------------------------------- wiring

def test_core_prompts_are_bound_from_the_store():
    from freeda_app.runtime import assistant
    from freeda_app.runtime import local_qwen_client as lqc

    assert assistant.S == prompts.get("assistant.desktop")
    assert lqc.PLAIN_SYSTEM == prompts.get("assistant.plain")
    assert lqc.OPENCODE_SYSTEM == prompts.get("code.opencode")
    assert lqc.NO_TOOLS_NOTICE == prompts.get("assistant.no_tools")


def test_session_prompts_are_bound_from_the_store():
    from freeda_app.runtime import local_qwen_client as lqc
    from freeda_app.runtime import session_summary_prompt as ssp

    assert lqc.TITLE_SYSTEM == prompts.get("session.title")
    assert lqc.COMPACT_SYSTEM == prompts.get("session.compact")
    assert ssp.SUMMARISER_PROMPT == prompts.get("session.summariser")


def test_mode_notes_come_from_the_store():
    from freeda_app.runtime import context

    assert context.MODE_NOTES == prompts.values("mode.notes")


def test_widget_prompts_are_bound_from_the_store():
    from freeda_app.surfaces import freeda
    from freeda_app.surfaces import main
    from freeda_app.surfaces import news_widget

    assert news_widget.SYSTEM_PROMPT == prompts.get("widget.news.terse")
    assert freeda.NEWS_SYSTEM_PROMPT == prompts.get("widget.news.terse")
    assert main.SYSTEM_PROMPT == prompts.get("widget.news.tech_terse")


def test_music_prompts_are_bound_from_the_store():
    from freeda_app.integrations import song_info

    assert song_info.INFO_PROMPT == prompts.get("music.info")
    assert song_info.UPGRADE_PROMPT == prompts.get("music.upgrade")
    assert song_info.ASK_PROMPT == prompts.get("music.ask")


def test_identity_blocks_come_from_the_store():
    from freeda_app.runtime import local_qwen_client as lqc
    from freeda_app.bridges import mobile_bridge as mb

    assert lqc.IDENTITY_BLOCKS == prompts.values("identity.blocks")
    assert mb.PRINCIPAL_NOTES == prompts.values("identity.notes")


def test_identity_blocks_still_guard_the_partner():
    # The single-store move must not weaken the hard boundary.
    assert "That's private to Tasha." in prompts.values("identity.blocks")["family"]
    assert "That's private to Tasha." in prompts.values("identity.notes")["family"]
