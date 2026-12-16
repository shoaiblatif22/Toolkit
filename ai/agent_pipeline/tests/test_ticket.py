from pydantic_ai.models.test import TestModel

from agent_pipeline.agents.ticket import create_story_issue, refine_story, triage_issue
from agent_pipeline.github import labels
from agent_pipeline.story_format import story_from_issue

from .test_story_format import FORM_BODY

STORY = {
    "title": "Save basket",
    "user_story": "As a shopper, I want to save my basket, so that I can buy later.",
    "requirements": ["Basket persists for 30 days"],
    "user_flow": "Add items, leave, come back.",
    "acceptance_criteria": ["Given a basket, when I return, then it is restored"],
    "testing": "Unit test for expiry.",
}


def test_refine_returns_story_and_history(github):
    model = TestModel(custom_output_args={"story": STORY, "questions": ["Guests too?"]})
    refined, history = refine_story({"title": "save basket", "user_story": "keep my stuff"}, model,
                                    github=github)
    assert refined.story.title == "Save basket"
    assert refined.questions == ["Guests too?"]
    assert history
    again, _ = refine_story({}, model, github=github, history=history, feedback="Yes, guests too")
    assert again.story.title == "Save basket"


def test_created_issue_parses_back_and_is_ready(github):
    model = TestModel(custom_output_args={"story": STORY})
    refined, _ = refine_story("save basket", model, github=github)
    issue = create_story_issue(github, refined.story)
    assert github.label_names(issue["number"]) == {labels.STORY, labels.READY}
    assert story_from_issue(issue["title"], issue["body"]) == refined.story


def test_triage_missing_sections_needs_info_without_llm(github):
    github.add_issue(1, "[Story]: x", "### Story\n\nAs a user", [labels.STORY, labels.TRIAGE])
    check = triage_issue(github, 1, model="this-model-is-never-called")
    assert not check.ready
    assert github.label_names(1) == {labels.STORY, labels.NEEDS_INFO}
    assert "Acceptance Criteria" in github.comments[0][1]


def test_triage_complete_story_uses_agent_verdict(github):
    github.add_issue(2, "[Story]: Save basket", FORM_BODY, [labels.STORY, labels.TRIAGE])
    model = TestModel(custom_output_args={"ready": True, "problems": [], "comment": "Queued."})
    check = triage_issue(github, 2, model)
    assert check.ready
    assert github.label_names(2) == {labels.STORY, labels.READY}
