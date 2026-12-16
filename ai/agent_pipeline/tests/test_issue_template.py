"""The copyable issue form must produce issues the pipeline can parse."""

from pathlib import Path

import yaml

from agent_pipeline.story_format import REQUIRED, SECTIONS, story_from_issue

FORM = Path(__file__).parents[1] / "templates" / "ISSUE_TEMPLATE" / "story.yml"


def _fields():
    return [f for f in yaml.safe_load(FORM.read_text())["body"] if f["type"] != "markdown"]


def test_form_labels_match_parser_headings():
    labels = {f["attributes"]["label"] for f in _fields()}
    assert set(SECTIONS.values()) <= labels


def test_required_sections_are_required_in_form():
    required = {f["attributes"]["label"] for f in _fields()
                if f.get("validations", {}).get("required")}
    assert {SECTIONS[k] for k in REQUIRED} <= required


def test_submitted_form_parses():
    # GitHub renders a submitted form as "### <label>" sections.
    answers = {
        "Story": "As a user, I want X, so that Y.",
        "Requirements": "- Does X",
        "User Interaction / Design / User Flow": "1. Click X",
        "Acceptance Criteria": "- [ ] Given A, when B, then C",
        "Testing": "- Unit: X",
        "Depends on": "#12",
        "Out of scope": "_No response_",
        "Definition of done": "- Docs updated",
    }
    body = "\n\n".join(f"### {f['attributes']['label']}\n\n{answers[f['attributes']['label']]}"
                       for f in _fields())
    story = story_from_issue("[Story]: Do X", body)
    assert story.acceptance_criteria == ["Given A, when B, then C"]
    assert story.depends_on == [12]
    assert story.definition_of_done
