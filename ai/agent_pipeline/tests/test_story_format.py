import pytest

from agent_pipeline.models import Story
from agent_pipeline.story_format import (
    issue_title,
    missing_sections,
    parse_depends_on,
    render_issue_body,
    story_from_issue,
)

FORM_BODY = """### Story

As a shopper, I want to save my basket, so that I can buy later.

### Requirements

- Basket persists for 30 days
- Works for guests

### User Interaction / Design / User Flow

1. Add items
2. Close the tab
3. Come back and see the basket

### Acceptance Criteria

- [ ] Given a basket, when I return within 30 days, then it is restored
- [ ] Given a basket older than 30 days, when I return, then it is empty

### Testing

Unit tests for expiry; integration test through the basket API.

### Depends on

#12, #15

### Out of scope

_No response_
"""


def test_parse_issue_form_body():
    story = story_from_issue("[Story]: Save basket", FORM_BODY)
    assert story.title == "Save basket"
    assert story.requirements == ["Basket persists for 30 days", "Works for guests"]
    assert len(story.acceptance_criteria) == 2
    assert story.acceptance_criteria[0].startswith("Given a basket")
    assert story.depends_on == [12, 15]
    assert story.out_of_scope is None


def test_round_trip():
    story = story_from_issue("Save basket", FORM_BODY)
    again = story_from_issue(issue_title(story), render_issue_body(story))
    assert again == story


def test_missing_sections_reported():
    body = "### Story\n\nAs a user...\n\n### Testing\n\n_No response_\n"
    assert missing_sections(body) == [
        "Requirements", "User Interaction / Design / User Flow", "Acceptance Criteria", "Testing"]
    with pytest.raises(ValueError, match="Requirements"):
        story_from_issue("x", body)


def test_depends_on_empty():
    assert parse_depends_on("### Story\n\nx") == []


def test_render_has_template_headings():
    s = Story(title="T", user_story="As a", requirements=["r"], user_flow="f",
              acceptance_criteria=["Given a, when b, then c"], testing="t")
    body = render_issue_body(s)
    assert "### Acceptance Criteria\n\n- [ ] Given a, when b, then c" in body
    assert "### User Interaction / Design / User Flow" in body
