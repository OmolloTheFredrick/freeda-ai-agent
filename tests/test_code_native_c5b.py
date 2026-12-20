"""Phase C5b tests: the nested sub-agent timeline (spec §22 C5).

A native ``code_task`` streams its sub-agent's steps tagged with
``parent_call_id``/``agent``/``child_session``. C5b carries those fields to every
surface (the phone's bridge frame and the live-turn block) and nests the steps
under the parent ``code_task`` card in the desktop workspace.

The page is one string (``workspace.PAGE``) and runs inside the webview, so the
UI tests pin the structure the nesting relies on, the same way
``test_workspace_fold.py`` does for the fold.
"""
from __future__ import annotations

import asyncio
import re

import pytest

from freeda_app.tools import code_task_tools
from freeda_app.runtime import live_turn
from freeda_app.tools import memory_file_tools
from freeda_app.bridges import mobile_bridge
from freeda_app.surfaces import workspace

from test_code_native import _DummyClient, _FakeAdapter, _repo, _wire


@pytest.fixture(autouse=True)
def _reset_task_state():
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    code_task_tools._HOST["client"] = None
    code_task_tools._PARENT["turn"] = None
    memory_file_tools.set_tainted(False)
    yield
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    memory_file_tools.set_tainted(False)


# --------------------------------------------------------------------------- #
# the bridge frame keeps the provenance (the phone's view)
# --------------------------------------------------------------------------- #
def test_a_sub_agent_tool_start_keeps_its_provenance():
    frame = mobile_bridge._wire_event(
        "tool_start",
        {"name": "shell", "args": {"cmd": "ls"}, "parent_call_id": "call-1",
         "agent": "opencode", "child_session": "ses_1"})
    assert frame == {"name": "shell", "args": {"cmd": "ls"},
                     "parent_call_id": "call-1", "agent": "opencode",
                     "child_session": "ses_1"}


def test_a_sub_agent_tool_end_keeps_its_provenance():
    frame = mobile_bridge._wire_event(
        "tool_end",
        {"name": "shell", "result": "ok", "error": False,
         "parent_call_id": "call-1", "agent": "codex"})
    assert frame["parent_call_id"] == "call-1"
    assert frame["agent"] == "codex"
    assert "child_session" not in frame


def test_a_flag_0_tool_frame_is_unchanged():
    # Native mode off: no provenance is present, so the frame is byte-identical
    # to C1's shape (this is what the flag-off regression guards).
    assert mobile_bridge._wire_event(
        "tool_start", {"name": "shell", "args": {"cmd": "ls"}}) == {
            "name": "shell", "args": {"cmd": "ls"}}


# --------------------------------------------------------------------------- #
# the live-turn block keeps the provenance (adopted/reopened turns)
# --------------------------------------------------------------------------- #
def test_a_tool_block_keeps_the_provenance():
    data: dict = {}
    live_turn._apply_ops(data, [(
        "tool_start",
        {"name": "shell", "args": {"cmd": "ls"}, "parent_call_id": "call-1",
         "agent": "opencode", "child_session": "ses_1"})])
    block = data["blocks"][0]
    assert block["parent_call_id"] == "call-1"
    assert block["agent"] == "opencode"
    assert block["child_session"] == "ses_1"


def test_a_flag_0_tool_block_is_unchanged():
    data: dict = {}
    live_turn._apply_ops(data, [(
        "tool_start", {"name": "shell", "args": {"cmd": "ls"}})])
    assert data["blocks"] == [{"kind": "tool", "name": "shell",
                               "args": {"cmd": "ls"}}]


# --------------------------------------------------------------------------- #
# end to end: code_task -> emitted event -> surface frame
# --------------------------------------------------------------------------- #
def test_a_sub_agent_step_reaches_the_surface_with_its_parent(
        monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    captured = []
    client = _DummyClient()
    client._code_task_emit = lambda kind, payload: captured.append((kind, payload))
    adapter = _FakeAdapter(
        text="ok", events=[("tool_start", {"name": "shell", "args": {"cmd": "ls"}})])
    _wire(monkeypatch, repo, adapter, client=client)

    from freeda_core import access

    with access.use(access.OWNER_LOCAL):
        asyncio.run(code_task_tools.CodeTaskTool().execute(
            "call-7", {"brief": "do the thing"}))

    parents = [p for k, p in captured
               if k == "tool_start" and str(p.get("name", "")).startswith("code_task:")]
    children = [p for k, p in captured
                if k == "tool_start" and p.get("name") == "shell"]
    assert parents and children
    # The parent card and its step share one call id, so the surface can nest.
    assert all(p["parent_call_id"] == "call-7" for p in parents + children)
    frame = mobile_bridge._wire_event("tool_start", children[0])
    assert frame["parent_call_id"] == "call-7"
    assert frame["agent"] == "fake"


def test_the_desktop_dispatch_keeps_the_provenance():
    # The workspace's client-event handler is what turns a bridge event into the
    # JS `tool_start`/`tool_end` frame; it must not drop the sub-agent fields.
    import threading

    class _Fake:
        def __init__(self):
            self._lock = threading.Lock()
            self._active = True
            self._stop = False
            self._tool_seq = 0
            self._tool_calls = {}
            self._tool_ids = {}
            self.frames = []

        def _emit(self, kind, payload):
            self.frames.append((kind, payload))
            return True

        def _log(self, *args):
            pass

    fake = _Fake()
    workspace.WorkspaceApi._on_client_event(
        fake, "tool_start",
        {"name": "shell", "args": {"cmd": "ls"}, "parent_call_id": "call-1",
         "agent": "opencode", "child_session": "ses_1"})
    kind, frame = fake.frames[-1]
    assert kind == "tool_start"
    assert frame["parent_call_id"] == "call-1"
    assert frame["agent"] == "opencode"
    assert frame["child_session"] == "ses_1"

    workspace.WorkspaceApi._on_client_event(
        fake, "tool_start", {"name": "shell", "args": {"cmd": "ls"}})
    _, plain = fake.frames[-1]
    assert "parent_call_id" not in plain and "agent" not in plain


# --------------------------------------------------------------------------- #
# the desktop page nests the steps under the parent card
# --------------------------------------------------------------------------- #
def _script() -> str:
    blocks = re.findall(r"<script>(.*?)</script>", workspace.PAGE, re.S)
    assert blocks, "workspace.PAGE has no inline script"
    return blocks[-1]


def test_the_page_keeps_a_host_per_parent_call():
    script = _script()
    assert "let nestedHosts = {};" in script
    assert "const parentHost = (!isParent && pcid) ? nestedHosts[pcid] : null;" in script
    assert "nestedHosts[pcid] = box;" in script
    # A new turn starts with no hosts, so a stale card cannot capture a step.
    assert "tools = {}; nestedHosts = {};" in script


def test_a_step_nests_under_its_code_task_card():
    script = _script()
    tool = script.split("function toolStart(p)")[1].split("function toolEnd")[0]
    # The parent is the code_task card; anything else with its call id nests.
    assert "const isParent = /^code_task:/.test(String(name || ''));" in tool
    assert "parentHost.appendChild(d);" in tool
    assert "d.dataset.subtool = '1';" in tool
    assert "box.className = 'substeps';" in tool


def test_a_nested_step_does_not_drive_the_fold():
    script = _script()
    end = script.split("function toolEnd({ id, result, ms, error })")[1].split(
        "function appendText")[0]
    assert "if (d.dataset.subtool !== '1') {" in end


def test_history_and_adopted_turns_pass_the_provenance():
    script = _script()
    history = script.split("function historyTool(turnEl, tool)")[1].split(
        "// Transcript paging")[0]
    assert "parent_call_id: tool.parent_call_id" in history
    assert "agent: tool.agent" in history
    assert "child_session: tool.child_session" in history
    paint = script.split("function paintAdoptedProgress")[1].split(
        "function updateAdoptedLive")[0]
    assert "parent_call_id: b && b.parent_call_id" in paint
    assert "parent_call_id: data.parent_call_id" in paint


def test_the_nested_timeline_has_a_style():
    assert ".substeps {" in workspace.PAGE
    assert ".substeps > details.tool" in workspace.PAGE