"""The shared git surface behind the IDE and the GitHub app (gitkit).

`ide.py` embeds its page in the workspace and reaches Python through
`WorkspaceApi.ide_call`; `github.py` is a standalone app. Both inherit
`gitkit.GitApiMixin`, so the contract has three parts: the mixin's methods exist
on both Api classes, the workspace allowlist names every one of them, and the
page's `call('…')` names are all real methods (no dead button can ship).
"""
from __future__ import annotations

import inspect
import re
import subprocess

import pytest

from freeda_app.shared import gitkit
from freeda_app.surfaces import github
from freeda_app.surfaces import ide
from freeda_app.surfaces import workspace


def _git(repo, *args: str) -> None:
    subprocess.run(["git", "-C", str(repo), *args], check=True, capture_output=True, text=True)


@pytest.fixture()
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    _git(path, "init", "-q")
    _git(path, "config", "user.email", "test@example.com")
    _git(path, "config", "user.name", "Test")
    (path / "a.txt").write_text("hello\n", encoding="utf-8")
    _git(path, "add", "a.txt")
    _git(path, "commit", "-qm", "init")
    return path


def _page_calls(page: str) -> set[str]:
    return set(re.findall(r"call\(['\"]([a-zA-Z_][\w]*)['\"]", page))


def _mixin_git_methods() -> set[str]:
    return {name for name, _ in inspect.getmembers(gitkit.GitApiMixin, inspect.isfunction)
            if name.startswith("git_")}


def test_workspace_allowlist_names_every_mixin_method():
    assert _mixin_git_methods() <= workspace.WorkspaceApi._IDE_METHODS


def test_the_ide_page_only_calls_methods_the_workspace_allows():
    for name in _page_calls(ide.PAGE):
        assert name in workspace.WorkspaceApi._IDE_METHODS, name
        assert callable(getattr(ide.Api, name, None)), name


def test_the_github_page_only_calls_real_api_methods():
    for name in _page_calls(github.PAGE):
        assert callable(getattr(github.Api, name, None)), name


def test_ide_and_github_read_the_same_repository(repo):
    ide_api = ide.Api(root=str(repo))
    gh_api = github.Api(root=str(repo))

    ide_status = ide_api.git_status()
    gh_status = gh_api.git_status()
    assert ide_status["ok"] and gh_status["ok"]
    assert ide_status["repo"] is True and gh_status["repo"] is True
    assert ide_status["branch"] == gh_status["branch"]
    assert ide_status["oid"] == gh_status["oid"]

    assert ide_api.list_files()["git"] is True
    assert [c["sha"] for c in ide_api.git_log(5)["commits"]] == \
           [c["sha"] for c in gh_api.git_log(5)["commits"]]


def test_workspace_ide_call_routes_to_the_git_surface(repo):
    api = workspace.WorkspaceApi.__new__(workspace.WorkspaceApi)
    api._ide = ide.Api(root=str(repo))

    assert api.ide_call("git_status")["repo"] is True
    assert api.ide_call("git_log", [5])["ok"] is True
    assert api.ide_call("not_a_method")["ok"] is False


def test_github_boot_and_local_summary_work_without_gh(repo, monkeypatch):
    # No network or real `gh` in a test: the Local tab must still answer.
    monkeypatch.setattr(gitkit.GitHub, "auth", lambda self: {
        "available": False, "authed": False, "user": ""})

    api = github.Api(root=str(repo))
    boot = api.boot()
    assert boot["ok"] is True
    assert boot["gh"]["authed"] is False
    assert boot["local"]["repo"] is True

    local = api.local_summary(5)
    assert local["ok"] is True and local["repo"] is True
    assert local["status"]["branch"]
    assert local["commits"] and local["branches"]["current"] == local["status"]["branch"]
    assert local["worktrees"][0]["current"] is True


def test_github_set_root_moves_the_repository(repo, tmp_path):
    other = tmp_path / "other"
    other.mkdir()
    _git(other, "init", "-q")

    api = github.Api(root=str(repo))
    assert api.git_status()["repo"] is True

    moved = api.set_root(str(other))
    assert moved["ok"] is True and moved["local"]["repo"] is True
    assert api.git_status()["ok"] is True