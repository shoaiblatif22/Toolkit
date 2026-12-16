from pathlib import Path

import pytest
from streamlit.testing.v1 import AppTest

from agent_pipeline.github.client import GitHubClient

from .conftest import FakeGitHub

APP = Path(__file__).parents[1] / "src" / "agent_pipeline" / "ui" / "app.py"


@pytest.fixture
def fake(monkeypatch, tmp_path):
    cfg = tmp_path / "pipeline.yaml"
    cfg.write_text("repo: acme/app\nmodels: {ticket: test}\ncommands: {unit_tests: 'true'}\n")
    monkeypatch.setenv("PIPELINE_CONFIG", str(cfg))
    fake = FakeGitHub()
    for name in ("list_issues", "search_issues", "create_issue", "get_issue"):
        monkeypatch.setattr(GitHubClient, name, lambda self, *a, _n=name, **k: getattr(fake, _n)(*a, **k))
    return fake


def test_draft_refine_and_create(fake):
    at = AppTest.from_file(str(APP), default_timeout=30).run()
    assert not at.exception
    at.text_input(key="draft_title").input("Save basket")
    at.text_area(key="draft_user_story").input("As a shopper I want to save my basket")
    at.button[0].click().run()  # form submit: Refine
    assert not at.exception
    assert any("Refined story" in s.value for s in at.subheader)
    create = next(b for b in at.button if b.label == "Create issue on GitHub")
    create.click().run()
    assert not at.exception
    assert fake.issues, "issue was created"
    issue = next(iter(fake.issues.values()))
    assert {lbl["name"] for lbl in issue["labels"]} == {"story", "agent:ready"}
    assert "### Acceptance Criteria" in issue["body"]
