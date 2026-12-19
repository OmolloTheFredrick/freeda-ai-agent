"""Phase C2 tests: native code mode (spec §22) behind FREEDA_CODE_NATIVE=1.

* the project-root jail: ``..``, symlink escapes, ``.git``, secrets, size caps
* the direct tools: code_read / code_search / code_diff / git_status / code_patch
* code_task / code_status / code_cancel: events, timeout, cancel, concurrency,
  needs_approval, taint, result cap
* native routing: flag 0 stays byte-identical to C1, flag 1 runs on PyClaw
"""
from __future__ import annotations

import asyncio
import os
import subprocess
import types

import pytest

from freeda_app.runtime import approvals
from freeda_app.runtime import code_backend
from freeda_app.tools import code_task_tools
from freeda_app.runtime import context
from freeda_app.runtime import local_qwen_client as lqc
from freeda_app.tools import memory_file_tools
from freeda_core import access, coding_agents
from freeda_core import codetools
from freeda_core import opencode_abort
from freeda_core.codetools import (
    CodeDiffTool, CodePatchTool, CodeReadTool, CodeSearchTool, GitStatusTool,
    JailError, ProjectRoot,
)

from test_access import SAMPLE


# --------------------------------------------------------------------------- #
# fixtures
# --------------------------------------------------------------------------- #
@pytest.fixture(autouse=True)
def _reset_task_state(monkeypatch):
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    code_task_tools._HOST["client"] = None
    code_task_tools._PARENT["turn"] = None
    memory_file_tools.set_tainted(False)
    yield
    code_task_tools._TASKS.clear()
    code_task_tools._ACTIVE.clear()
    memory_file_tools.set_tainted(False)


@pytest.fixture
def no_interrupt(monkeypatch):
    """Keep code_task's kill path off the network in tests."""
    monkeypatch.setattr(opencode_abort, "interrupt_session", lambda *a, **k: False)


def _repo(tmp_path):
    repo = tmp_path / "proj ect"      # a space on purpose: paths must be quoted
    repo.mkdir()
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.email", "t@t"], check=True)
    subprocess.run(["git", "-C", str(repo), "config", "user.name", "t"], check=True)
    (repo / "note.txt").write_text("old\n", encoding="utf-8")
    subprocess.run(["git", "-C", str(repo), "add", "."], check=True)
    subprocess.run(["git", "-C", str(repo), "commit", "-qm", "init"], check=True)
    return repo


def _text(result) -> str:
    return result.content[0]["text"]


class _DummyClient:
    """Just enough LocalLMClient for the OpenCode adapter's host contract."""

    _turn_principal = None

    def _opencode_provider(self):
        return None

    def _code_conversation(self):
        return "conv-code"

    def _split_messages(self, messages):
        return ("", messages[-1]["content"])

    def _last_user(self, messages):
        return messages[-1]["content"]

    def _noted(self, system, *args, **kwargs):
        return system

    def _model_config(self, *args, **kwargs):
        return None

    def abort(self):
        return True


class _FakeAdapter:
    """A scripted coding-agent adapter."""

    def __init__(self, *, text="done", tools=(), delay=0.0, events=()):
        self.text = text
        self.tools = list(tools)
        self.delay = delay
        self.events = list(events)
        self.cancelled = False
        self.runs = 0

    async def run(self, task, on_event=None):
        self.runs += 1
        if on_event is not None:
            on_event("session", "ses_fake_1")
            for kind, payload in self.events:
                on_event(kind, payload)
        if self.delay:
            await asyncio.sleep(self.delay)
        return coding_agents.CodeResult({
            "id": "ses_fake_1", "object": "chat.completion", "model": "fake",
            "choices": [{"index": 0, "message": {"role": "assistant",
                                                 "content": self.text},
                          "finish_reason": "stop"}],
            "usage": {"total_tokens": 1}, "tools_used": list(self.tools),
            "route": "fake", "provider": "fake"}, backend="fake")

    def cancel(self):
        self.cancelled = True
        return True


def _wire(monkeypatch, repo, adapter, client=None):
    monkeypatch.setattr(code_backend, "folder", lambda: str(repo))
    monkeypatch.setattr(code_backend, "backend", lambda: "fake")
    code_task_tools._HOST["client"] = client or _DummyClient()
    monkeypatch.setattr(coding_agents, "adapter_for", lambda name, host: adapter)


# --------------------------------------------------------------------------- #
# the jail
# --------------------------------------------------------------------------- #
def test_jail_rejects_dotdot(tmp_path):
    root = ProjectRoot(str(tmp_path))
    with pytest.raises(JailError):
        root.resolve("../outside")


def test_jail_rejects_symlink_escape(tmp_path):
    repo = _repo(tmp_path)
    target = tmp_path / "outside.txt"
    target.write_text("secret", encoding="utf-8")
    (repo / "link").symlink_to(target)
    root = ProjectRoot(str(repo))
    with pytest.raises(JailError):
        root.resolve("link")


def test_jail_rejects_env_and_git_writes(tmp_path):
    root = ProjectRoot(str(tmp_path))
    (tmp_path / ".env").write_text("KEY=1", encoding="utf-8")
    (tmp_path / ".git").mkdir()
    with pytest.raises(JailError):
        root.resolve(".env", write=True)
    with pytest.raises(JailError):
        root.resolve(".git/config", write=True)
    # Safe templates are readable.
    assert root.resolve(".env.example").name == ".env.example"


def test_jail_allows_a_plain_relative_path(tmp_path):
    root = ProjectRoot(str(tmp_path))
    (tmp_path / "a.txt").write_text("hi", encoding="utf-8")
    assert root.resolve("a.txt").name == "a.txt"


def test_code_read_numbers_lines_and_caps_size(tmp_path):
    repo = _repo(tmp_path)
    big = "x" * 250_000
    (repo / "big.txt").write_text(big, encoding="utf-8")
    read = CodeReadTool()
    out = asyncio.run(read.execute("c1", {"path": "note.txt", "root": str(repo)}))
    assert "1  old" in _text(out)
    big_out = asyncio.run(read.execute("c2", {"path": "big.txt", "root": str(repo)}))
    text = _text(big_out)
    assert "truncated" in text
    assert len(text) < 250_000


def test_code_search_finds_and_escapes(tmp_path):
    repo = _repo(tmp_path)
    (repo / "src").mkdir()
    (repo / "src" / "a.py").write_text("needle here\nother\nneedle again\n", encoding="utf-8")
    search = CodeSearchTool()
    out = asyncio.run(search.execute("c1", {"pattern": "needle", "root": str(repo)}))
    assert _text(out).count("needle") == 2
    assert "src/a.py:1:" in _text(out)
    # A bad regex falls back to a literal substring.
    out2 = asyncio.run(search.execute("c2", {"pattern": "needle(", "root": str(repo)}))
    assert "needle" in _text(out2)


def test_code_diff_and_git_status_read_the_repo(tmp_path):
    repo = _repo(tmp_path)
    (repo / "note.txt").write_text("new\n", encoding="utf-8")
    diff = asyncio.run(CodeDiffTool().execute("c1", {"root": str(repo)}))
    assert "note.txt" in _text(diff) and "-old" in _text(diff)
    status = asyncio.run(GitStatusTool().execute("c2", {"root": str(repo)}))
    assert "M" in _text(status)


def test_code_patch_applies_only_with_approval(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    patch = "--- a/note.txt\n+++ b/note.txt\n@@ -1 +1 @@\n-old\n+new\n"
    monkeypatch.setattr(codetools, "_ask_patch",
                        lambda args, targets: _async(True, ""))
    out = asyncio.run(CodePatchTool().execute("c1", {"patch": patch,
                                                     "root": str(repo)}))
    assert "applied" in _text(out)
    assert (repo / "note.txt").read_text(encoding="utf-8") == "new\n"

    # Denied: the file keeps its approved value.
    (repo / "note.txt").write_text("old\n", encoding="utf-8")
    monkeypatch.setattr(codetools, "_ask_patch",
                        lambda args, targets: _async(False, "denied"))
    out = asyncio.run(CodePatchTool().execute("c2", {"patch": patch,
                                                     "root": str(repo)}))
    assert "not approved" in _text(out)
    assert (repo / "note.txt").read_text(encoding="utf-8") == "old\n"


def test_code_patch_refuses_an_escaping_path(tmp_path, monkeypatch):
    repo = _repo(tmp_path)
    patch = "--- a/note.txt\n+++ b/../evil.txt\n@@ -1 +1 @@\n-old\n+new\n"
    monkeypatch.setattr(codetools, "_ask_patch",
                        lambda args, targets: _async(True, ""))
    out = asyncio.run(CodePatchTool().execute("c1", {"patch": patch,
                                                     "root": str(repo)}))
    assert out.is_error and "refusing to patch" in _text(out)
    assert not (repo.parent / "evil.txt").exists()


async def _async(value, reason=""):
    return value, reason


# --------------------------------------------------------------------------- #
# code_task / code_status / code_cancel
# --------------------------------------------------------------------------- #
def test_code_task_streams_events_with_provenance(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    captured = []
    client = _DummyClient()
    client._code_task_emit = lambda kind, payload: captured.append((kind, payload))
    adapter = _FakeAdapter(text="all done")
    _wire(monkeypatch, repo, adapter, client=client)

    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "call-1", {"brief": "do the thing"}))

    kinds = [k for k, _ in captured]
    assert "session" in kinds and "tool_start" in kinds and "tool_end" in kinds
    for _kind, payload in captured:
        assert payload["parent_call_id"] == "call-1"
        assert payload["agent"] == "fake"
    assert any(p.get("child_session") == "ses_fake_1" for k, p in captured if k == "session")
    assert "all done" in _text(out)
    assert code_task_tools._TASKS and list(code_task_tools._TASKS.values())[0].status == "complete"


def test_code_task_times_out_and_kills_the_child(monkeypatch, freeda_home, tmp_path,
                                                no_interrupt):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter(text="never", delay=5.0)
    _wire(monkeypatch, repo, adapter)
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "call-t", {"brief": "slow", "timeout": 0.2}))
    text = _text(out)
    assert "status=timeout" in text
    assert adapter.cancelled is True          # the adapter was asked to stop
    assert code_task_tools._ACTIVE == {}      # the tree was released


def test_code_task_cancel_kills_the_child(monkeypatch, freeda_home, tmp_path,
                                         no_interrupt):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter(text="never", delay=5.0)
    _wire(monkeypatch, repo, adapter)

    async def scenario():
        with access.use(access.OWNER_LOCAL):
            tool = code_task_tools.CodeTaskTool()
            running = asyncio.create_task(tool.execute("call-c", {"brief": "go"}))
            for _ in range(100):
                if code_task_tools._ACTIVE:
                    break
                await asyncio.sleep(0.05)
            task = code_task_tools._TASKS[code_task_tools._ACTIVE[os.path.realpath(str(repo))]]
            task.cancel_requested = True
            await code_task_tools._kill(task)
            return await running

    out = asyncio.run(scenario())
    assert "status=cancelled" in _text(out)
    assert adapter.cancelled is True


def test_code_task_refuses_a_second_task_on_the_same_tree(monkeypatch,
                                                           freeda_home, tmp_path,
                                                           no_interrupt):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter(text="never", delay=5.0)
    _wire(monkeypatch, repo, adapter)

    async def scenario():
        with access.use(access.OWNER_LOCAL):
            tool = code_task_tools.CodeTaskTool()
            first = asyncio.create_task(tool.execute("c1", {"brief": "one"}))
            for _ in range(100):
                if code_task_tools._ACTIVE:
                    break
                await asyncio.sleep(0.05)
            second = await tool.execute("c2", {"brief": "two"})
            task = code_task_tools._TASKS[code_task_tools._ACTIVE[
                os.path.realpath(str(repo))]]
            task.cancel_requested = True
            await code_task_tools._kill(task)
            return second, await first

    second_out, first_out = asyncio.run(scenario())
    assert second_out.is_error and "already running" in _text(second_out)
    assert "status=cancelled" in _text(first_out)


def test_code_task_needs_approval_when_the_grant_denies(monkeypatch,
                                                        freeda_home, access_config,
                                                        tmp_path):
    repo = _repo(tmp_path)
    access_config(SAMPLE)
    # A denial asks the owner; keep the broker off any UI another test may have
    # left registered so the request falls back to "no-ui" and returns at once.
    monkeypatch.setattr(approvals.BROKER, "_sinks", [])

    class _Deny:
        def allows(self, tool):
            return tool != "code_task"

        def denial_reason(self, tool):
            return f"tier 'code' does not grant {tool}"

    monkeypatch.setattr(code_task_tools, "_task_grant",
                        lambda: (_Deny(), access.OWNER_LOCAL))
    adapter = _FakeAdapter(text="never")
    _wire(monkeypatch, repo, adapter)

    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "call-a", {"brief": "do it"}))
    text = _text(out)
    assert "needs_approval" in text
    assert adapter.runs == 0                 # never started
    assert any(r["event"] == "code_task_denied"
               for r in __import__("freeda_core").audit.read())


def test_code_task_taints_the_result_when_a_network_tool_ran(monkeypatch,
                                                            freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter(text="fetched", tools=("webfetch",))
    _wire(monkeypatch, repo, adapter)
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "call-n", {"brief": "look it up"}))
    text = _text(out)
    assert memory_file_tools._tainted() is True
    assert "tainted" in text


def test_code_task_caps_the_result_size(monkeypatch, freeda_home, tmp_path):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter(text="x" * 30_000)
    _wire(monkeypatch, repo, adapter)
    with access.use(access.OWNER_LOCAL):
        out = asyncio.run(code_task_tools.CodeTaskTool().execute(
            "call-c", {"brief": "write a lot"}))
    text = _text(out)
    assert len(text) <= code_task_tools.RESULT_CAP + 400
    assert "truncated" in text


def test_code_status_and_cancel_report_the_run(monkeypatch, freeda_home, tmp_path,
                                               no_interrupt):
    repo = _repo(tmp_path)
    adapter = _FakeAdapter(text="done", delay=5.0)
    _wire(monkeypatch, repo, adapter)

    async def scenario():
        with access.use(access.OWNER_LOCAL):
            tool = code_task_tools.CodeTaskTool()
            running = asyncio.create_task(tool.execute("c1", {"brief": "one"}))
            for _ in range(100):
                if code_task_tools._ACTIVE:
                    break
                await asyncio.sleep(0.05)
            status = await code_task_tools.CodeStatusTool().execute("s1", {})
            cancel = await code_task_tools.CodeCancelTool().execute("x1", {})
            final = await running
            return _text(status), _text(cancel), _text(final)

    with access.use(access.OWNER_LOCAL):
        status_text, cancel_text, final_text = asyncio.run(scenario())
    assert "running" in status_text
    assert "asked" in cancel_text
    assert "status=cancelled" in final_text


# --------------------------------------------------------------------------- #
# native routing: flag 0 byte-identical, flag 1 on PyClaw
# --------------------------------------------------------------------------- #
def test_combined_tools_flag_zero_is_empty(monkeypatch):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "0")
    assert context.combined_tools({"code"}) == []


def test_combined_tools_native_is_the_code_toolset(monkeypatch):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "1")
    names = context.combined_tools({"code"})
    for name in ("code_read", "code_search", "code_diff", "git_status",
                 "code_patch", "code_task", "code_status", "code_cancel",
                 "memory_search", "recall", "skill_read", "working_add"):
        assert name in names, name
    assert "exec" not in names and "bash" not in names


def test_resolve_native_code_route_runs_on_pyclaw(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "1")
    plan = lqc.LocalLMClient()._resolve({"code"})
    assert plan.name == "code" and plan.engine == "pyclaw"
    assert plan.tools is True and plan.provider == "active"
    assert plan.brain == "code"


def test_resolve_flag_zero_keeps_the_opencode_route(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "0")
    plan = lqc.LocalLMClient()._resolve({"code"})
    assert plan.provider == "opencode" and plan.tools is False


def test_native_code_turn_runs_on_pyclaw(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "1")
    client = lqc.LocalLMClient()
    monkeypatch.setattr(client, "_active_provider",
                        lambda: types.SimpleNamespace(name="tokenharbor",
                                                      base_url="http://127.0.0.1:9",
                                                      api_key="k", model="m"))
    seen = {}

    async def fake_pyclaw(messages, max_tokens, plan, on_event, ephemeral=False):
        seen["tools"] = plan.tools
        return {"route": plan.name}

    async def fail_code(*args, **kwargs):
        raise AssertionError("_run_code must not run in native code mode")

    monkeypatch.setattr(client, "_run_pyclaw", fake_pyclaw)
    monkeypatch.setattr(client, "_run_code", fail_code)
    out = asyncio.run(client._run_chat_once(
        [{"role": "user", "content": "hi"}], 100, {"code"}, None))
    assert seen["tools"] is True
    assert out["route"] == "code"


def test_flag_zero_code_turn_still_uses_run_code(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "0")
    client = lqc.LocalLMClient()
    monkeypatch.setattr(client, "_opencode_provider",
                        lambda: types.SimpleNamespace(name="opencode",
                                                      base_url="opencode",
                                                      api_key="none", model="m"))
    calls = []

    async def fake_code(messages, use_tools, on_event, provider):
        calls.append(provider)
        return {"route": "opencode"}

    monkeypatch.setattr(client, "_run_code", fake_code)
    out = asyncio.run(client._run_chat_once(
        [{"role": "user", "content": "hi"}], 100, {"code"}, None))
    assert calls and out["route"] == "opencode"


def test_native_code_turn_gets_turn_blocks(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "1")
    client = lqc.LocalLMClient()
    client._active_modes = {"code"}
    monkeypatch.setattr(client, "active_session_path", lambda: "/tmp/sess")
    from freeda_app.runtime import freeda_sessions
    import freeda_core.compaction as compaction
    import freeda_core.working as working
    monkeypatch.setattr(freeda_sessions, "describe", lambda path: {"id": "s1"})
    monkeypatch.setattr(freeda_sessions, "record",
                        lambda sid: {"active_segment": "/tmp/sess"})
    monkeypatch.setattr(compaction, "compact_chat_if_due",
                        lambda *a, **k: "[Handover from previous segment] hi")
    monkeypatch.setattr(working, "turn_block", lambda *a, **k: "[Working memory] n")
    messages = [{"role": "user", "content": "hello"}]
    client._apply_turn_blocks(messages, types.SimpleNamespace(name="code"))
    assert "[Handover from previous segment]" in messages[0]["content"]
    assert "[Working memory]" in messages[0]["content"]


def test_flag_zero_code_turn_skips_turn_blocks(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "0")
    client = lqc.LocalLMClient()
    messages = [{"role": "user", "content": "hello"}]
    client._apply_turn_blocks(messages, types.SimpleNamespace(name="code"))
    assert messages[0]["content"] == "hello"


def test_candidate_provider_native_code_runs_directly(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "1")
    client = lqc.LocalLMClient()
    cand = types.SimpleNamespace(provider="tokenharbor", model="deepseek-x",
                                 base_url="http://127.0.0.1:9", api_key="k",
                                 brain="code")
    prov = client._candidate_provider(cand, "code")
    assert prov.name == "tokenharbor" and prov.base_url.startswith("http")
    assert prov.model == "deepseek-x"


def test_candidate_provider_flag_zero_keeps_opencode(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "0")
    client = lqc.LocalLMClient()
    cand = types.SimpleNamespace(provider="tokenharbor", model="deepseek-x",
                                 base_url="http://127.0.0.1:9", api_key="k",
                                 brain="code")
    prov = client._candidate_provider(cand, "code")
    assert prov.name == "opencode" and prov.base_url == "opencode"


# --------------------------------------------------------------------------- #
# the abort path (0a)
# --------------------------------------------------------------------------- #
def test_interrupt_session_posts_to_the_service(monkeypatch):
    sent = {}

    class _Resp:
        def read(self):
            return b'{"interrupted": true}'

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(request, timeout=None):
        sent["url"] = request.full_url
        sent["headers"] = dict(request.headers)
        sent["method"] = request.method
        return _Resp()

    monkeypatch.setattr(opencode_abort.urllib.request, "urlopen", fake_urlopen)
    monkeypatch.setattr(opencode_abort, "service_url", lambda *a, **k: "http://svc:1")
    monkeypatch.setattr(opencode_abort, "auth_headers",
                        lambda: {"Authorization": "Basic abc"})
    assert opencode_abort.interrupt_session("ses 1") is True
    assert sent["method"] == "POST"
    assert sent["url"].endswith("/api/session/ses%201/interrupt")
    assert sent["headers"]["Authorization"] == "Basic abc"


def test_interrupt_session_needs_a_session_id():
    assert opencode_abort.interrupt_session("") is False


def test_interrupt_session_swallows_transport_errors(monkeypatch):
    def boom(*a, **k):
        raise OSError("connection refused")

    monkeypatch.setattr(opencode_abort.urllib.request, "urlopen", boom)
    assert opencode_abort.interrupt_session("ses_1", base_url="http://x",
                                            headers={}) is False


def test_service_url_parses_status_and_reports_stopped(monkeypatch):
    monkeypatch.setattr(opencode_abort.shutil, "which", lambda exe: "/usr/bin/opencode")
    monkeypatch.setattr(opencode_abort.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(
                            stdout="running at http://127.0.0.1:4096\n", stderr=""))
    assert opencode_abort.service_url() == "http://127.0.0.1:4096"
    monkeypatch.setattr(opencode_abort.subprocess, "run",
                        lambda *a, **k: types.SimpleNamespace(stdout="stopped\n",
                                                              stderr=""))
    assert opencode_abort.service_url() == ""


# --------------------------------------------------------------------------- #
# extra edge cases: the jail, the helpers and the flag-0 no-ops
# --------------------------------------------------------------------------- #
def test_project_root_rejects_a_non_directory(tmp_path):
    with pytest.raises(JailError):
        ProjectRoot(str(tmp_path / "nope"))


def test_project_root_refuses_writing_the_root_itself(tmp_path):
    with pytest.raises(JailError):
        ProjectRoot(str(tmp_path)).resolve(".", write=True)


def test_code_read_reports_a_directory_and_a_missing_file(tmp_path):
    repo = _repo(tmp_path)
    read = CodeReadTool()
    directory = asyncio.run(read.execute("c1", {"path": ".", "root": str(repo)}))
    missing = asyncio.run(read.execute("c2", {"path": "gone.py", "root": str(repo)}))
    assert "not a file" in _text(directory)
    assert "not a file" in _text(missing)


def test_code_search_bad_regex_falls_back_to_a_literal(tmp_path):
    repo = _repo(tmp_path)
    out = asyncio.run(CodeSearchTool().execute("c1", {"pattern": "old(",
                                                       "root": str(repo)}))
    assert out.is_error is False and "no matches" in _text(out)


def test_patch_targets_reads_the_plus_headers():
    assert codetools._patch_targets("+++ b/x.py\n+++ b/y.py\n") == ["x.py", "y.py"]
    assert codetools._patch_targets("+++ /dev/null\n") == []


def test_used_network_markers():
    assert code_task_tools._used_network(["bash", "web_search"]) is True
    assert code_task_tools._used_network(["mcp__fetch"]) is True
    assert code_task_tools._used_network(["bash", "code_read"]) is False
    assert code_task_tools._used_network(None) is False


def test_task_grant_wraps_the_principal_as_a_subagent(freeda_home):
    with access.use(access.OWNER_LOCAL):
        grant, principal = code_task_tools._task_grant()
    assert grant is None                       # no agents.toml under a fresh home
    assert principal.kind == "agent" and principal.parent == "owner"
    assert principal.id == "owner:code_task"


def test_task_render_flags_status_and_truncates():
    task = code_task_tools.TaskRun(id="ct-2", brief="x", tree="/t", backend="opencode",
                                   status="timeout", tainted=True,
                                   result="r" * (code_task_tools.RESULT_CAP + 5))
    text = code_task_tools._render(task)
    assert "status=timeout" in text and "truncated" in text and "tainted" in text


def test_code_cancel_with_no_running_task(freeda_home, tmp_path, monkeypatch):
    monkeypatch.setattr(code_backend, "folder", lambda: str(_repo(tmp_path)))
    out = asyncio.run(code_task_tools.CodeCancelTool().execute("x", {}))
    assert "no running code task" in _text(out)


def test_native_code_has_no_timeout_retry(monkeypatch, freeda_home):
    client = lqc.LocalLMClient()
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "1")
    assert client._timeout_retries(client._resolve({"code"})) == 0
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "0")
    assert client._timeout_retries(client._resolve({"code"})) == lqc.OPENCODE_RETRIES


def test_prime_native_code_tools_is_a_noop_with_flag_zero(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "0")
    memory_file_tools.set_tainted(True)
    lqc.LocalLMClient()._prime_native_code_tools()
    assert code_task_tools._HOST["client"] is None      # untouched
    assert memory_file_tools._tainted() is True         # untouched
    memory_file_tools.set_tainted(False)


def test_prime_native_code_tools_registers_and_clears_taint(monkeypatch, freeda_home):
    monkeypatch.setenv("FREEDA_CODE_NATIVE", "1")
    memory_file_tools.set_tainted(True)
    client = lqc.LocalLMClient()
    client._prime_native_code_tools()
    assert code_task_tools._HOST["client"] is client
    assert memory_file_tools._tainted() is False
