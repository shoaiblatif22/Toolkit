import subprocess

from langgraph.checkpoint.memory import InMemorySaver
from pydantic_ai.models.test import TestModel

from agent_pipeline.config import CommandsConfig, LimitsConfig, PipelineConfig
from agent_pipeline.github import labels
from agent_pipeline.graph import Runtime
from agent_pipeline.runner import run_issue

from .helpers import scripted
from .test_story_format import FORM_BODY

CRITERIA = [
    "Given a basket, when I return within 30 days, then it is restored",
    "Given a basket older than 30 days, when I return, then it is empty",
]


def _runtime(github, repo, *, coding, validation, unit="test -f basket.py"):
    cfg = PipelineConfig(
        repo="acme/app", workdir=str(repo),
        commands=CommandsConfig(unit_tests=unit, integration_tests="true"),
        limits=LimitsConfig(unit=2, integration=2, validation=2),
    )
    integration = TestModel(call_tools=[], custom_output_args={"summary": "wired in"})
    return Runtime(config=cfg, github=github,
                   models={"coding": coding, "integration": integration, "validation": validation})


def _coding_model():
    return scripted([("write_file", {"path": "basket.py", "content": "TTL_DAYS = 30\n"})],
                    {"summary": "Add basket", "files": [{"path": "basket.py", "summary": "new"}]})


def _validation(status="met"):
    return TestModel(call_tools=[], custom_output_args={
        "criteria": [{"criterion": c, "status": status, "evidence": "test_basket"} for c in CRITERIA],
        "requirement_gaps": [], "summary": "ok"})


def _issue(github):
    github.add_issue(7, "[Story]: Save basket", FORM_BODY, [labels.STORY, labels.IN_PROGRESS])


def test_happy_path_opens_pr_and_never_merges(github, git_repo):
    _issue(github)
    rt = _runtime(github, git_repo, coding=_coding_model(), validation=_validation())
    state = run_issue(rt, 7, checkpointer=InMemorySaver())
    assert state["status"] == "pr_open"
    assert github.label_names(7) == {labels.STORY, labels.PR_OPEN}
    pr = github.prs[0]
    assert pr["base"] == "main" and pr["head"].startswith("agent/issue-7-save-basket")
    assert "Closes #7" in pr["body"] and "| met |" in pr["body"]
    assert (git_repo / "basket.py").exists()
    # The branch was pushed; main is untouched.
    out = subprocess.run(["git", "ls-remote", "origin"], check=True, cwd=git_repo, capture_output=True,
                         text=True).stdout
    assert pr["head"] in out
    main_files = subprocess.run(["git", "ls-tree", "--name-only", "origin/main"], check=True,
                                cwd=git_repo,
                                capture_output=True, text=True).stdout.split()
    assert main_files == ["README.md"]


def test_unit_failures_escalate_after_limit(github, git_repo):
    _issue(github)
    rt = _runtime(github, git_repo, coding=_coding_model(), validation=_validation(),
                  unit="echo boom && false")
    state = run_issue(rt, 7, checkpointer=InMemorySaver())
    assert state["status"] == "blocked"
    assert state["attempts"]["unit"] == 2
    assert github.label_names(7) == {labels.STORY, labels.BLOCKED}
    assert "boom" in github.comments[-1][1]
    assert not github.prs


def test_validation_failure_loops_back_then_blocks(github, git_repo):
    _issue(github)
    rt = _runtime(github, git_repo, coding=_coding_model(), validation=_validation("not_met"))
    state = run_issue(rt, 7, checkpointer=InMemorySaver())
    assert state["status"] == "blocked"
    assert state["attempts"]["validation"] == 2
    assert len(state["changes"]) == 2  # coding ran again with the validator's feedback
    assert not github.prs


def test_unreadable_issue_needs_info(github, git_repo):
    github.add_issue(8, "[Story]: vague", "please make it better", [labels.STORY])
    rt = _runtime(github, git_repo, coding=_coding_model(), validation=_validation())
    state = run_issue(rt, 8, checkpointer=InMemorySaver())
    assert state["status"] == "needs_info"
    assert labels.NEEDS_INFO in github.label_names(8)
