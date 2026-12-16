"""A retry on a fresh runner picks up from the last checkpoint instead of starting over."""

import subprocess

import pytest
from pydantic_ai.models.function import FunctionModel

from agent_pipeline.github import labels
from agent_pipeline.runner import _checkpointer, run_issue

from .test_graph import _coding_model, _issue, _runtime, _validation


def _counting(model, calls: list[str], name: str):
    """Wrap a FunctionModel so each agent run is recorded."""
    inner = model.function

    def fn(messages, info):
        if len(messages) == 1:
            calls.append(name)
        return inner(messages, info)

    return FunctionModel(fn)


def _new_runner(git_repo):
    """Simulate a fresh Actions runner: back on main, agent branch only on origin."""
    branch = subprocess.run(["git", "branch", "--show-current"], cwd=git_repo, check=True,
                            capture_output=True, text=True).stdout.strip()
    subprocess.run(["git", "checkout", "-q", "main"], cwd=git_repo, check=True)
    subprocess.run(["git", "branch", "-q", "-D", branch], cwd=git_repo, check=True)
    assert not (git_repo / "basket.py").exists()


def test_crash_resumes_at_the_failed_stage(github, git_repo, tmp_path):
    db = str(tmp_path / "cp.sqlite")
    _issue(github)

    def boom(messages, info):
        raise RuntimeError("model API down")

    calls: list[str] = []
    rt = _runtime(github, git_repo, coding=_counting(_coding_model(), calls, "coding"),
                  validation=_validation(), integration=FunctionModel(boom))
    with pytest.raises(RuntimeError):
        run_issue(rt, 7, checkpointer=_checkpointer(db))
    assert calls == ["coding"]
    assert labels.BLOCKED in github.label_names(7)

    _new_runner(git_repo)
    github.issues[7]["labels"] = [{"name": labels.STORY}, {"name": labels.IN_PROGRESS}]
    rt = _runtime(github, git_repo, coding=_counting(_coding_model(), calls, "coding"),
                  validation=_validation())
    state = run_issue(rt, 7, checkpointer=_checkpointer(db))
    assert state["status"] == "pr_open"
    assert calls == ["coding"]  # coding was not run (or paid for) again
    assert (git_repo / "basket.py").exists()  # work restored from the pushed branch


def test_blocked_issue_resumes_from_failed_stage_with_counters_reset(github, git_repo, tmp_path):
    db = str(tmp_path / "cp.sqlite")
    _issue(github)
    calls: list[str] = []
    rt = _runtime(github, git_repo, coding=_counting(_coding_model(), calls, "coding"),
                  validation=_validation("not_met"))
    state = run_issue(rt, 7, checkpointer=_checkpointer(db))
    assert state["status"] == "blocked" and calls == ["coding", "coding"]

    _new_runner(git_repo)
    github.issues[7]["labels"] = [{"name": labels.STORY}, {"name": labels.IN_PROGRESS}]
    seen: list[str] = []
    rt = _runtime(github, git_repo, coding=_counting(_coding_model(), calls, "coding"),
                  validation=_validation(seen=seen))
    state = run_issue(rt, 7, checkpointer=_checkpointer(db))
    assert state["status"] == "pr_open"
    # Validation failed last, so it goes back to coding once with the feedback, then on.
    assert calls == ["coding", "coding", "coding"]
    assert state["attempts"].get("validation", 0) == 0


def test_fresh_start_ignores_checkpoint(github, git_repo, tmp_path):
    db = str(tmp_path / "cp.sqlite")
    _issue(github)
    calls: list[str] = []
    rt = _runtime(github, git_repo, coding=_counting(_coding_model(), calls, "coding"),
                  validation=_validation("not_met"))
    run_issue(rt, 7, checkpointer=_checkpointer(db))
    rt = _runtime(github, git_repo, coding=_counting(_coding_model(), calls, "coding"),
                  validation=_validation())
    state = run_issue(rt, 7, resume=False, checkpointer=_checkpointer(db))
    assert state["status"] == "pr_open"
    assert len(state["changes"]) == 1  # started again from fetch_issue



def test_cancelled_run_frees_the_queue(github, monkeypatch):
    from agent_pipeline import cli

    github.add_issue(7, "s", "", [labels.STORY, labels.IN_PROGRESS])
    monkeypatch.setattr(cli, "_runtime", lambda args: type("R", (), {"github": github})())
    assert cli.main(["cancelled"]) == 0
    assert github.label_names(7) == {labels.STORY, labels.BLOCKED}
    assert "pick up where it stopped" in github.comments[-1][1]
