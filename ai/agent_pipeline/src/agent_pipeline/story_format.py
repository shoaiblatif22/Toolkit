"""Render stories as issue markdown and parse issue bodies back into stories.

The headings match the labels in ``.github/ISSUE_TEMPLATE/story.yml``. GitHub renders an
issue form submission as ``### <label>`` sections, so issues made through the form and
issues made by the ticket agent have the same shape.
"""

from __future__ import annotations

import re

from .models import Story

TITLE_PREFIX = "[Story]: "

SECTIONS = {
    "user_story": "Story",
    "requirements": "Requirements",
    "user_flow": "User Interaction / Design / User Flow",
    "acceptance_criteria": "Acceptance Criteria",
    "testing": "Testing",
    "depends_on": "Depends on",
    "out_of_scope": "Out of scope",
}
REQUIRED = ["user_story", "requirements", "user_flow", "acceptance_criteria", "testing"]

_NO_RESPONSE = "_No response_"
_HEADING = re.compile(r"^###\s+(.+?)\s*$", re.MULTILINE)
_LIST_ITEM = re.compile(r"^\s*(?:[-*+]|\d+[.)])\s+(?:\[[ xX]\]\s+)?(.*\S)\s*$")
_ISSUE_REF = re.compile(r"#(\d+)")


def render_issue_body(story: Story) -> str:
    def bullets(items: list[str], checkbox: bool = False) -> str:
        mark = "- [ ] " if checkbox else "- "
        return "\n".join(mark + item for item in items) or _NO_RESPONSE

    parts = {
        "user_story": story.user_story,
        "requirements": bullets(story.requirements),
        "user_flow": story.user_flow,
        "acceptance_criteria": bullets(story.acceptance_criteria, checkbox=True),
        "testing": story.testing,
        "depends_on": ", ".join(f"#{n}" for n in story.depends_on) or _NO_RESPONSE,
        "out_of_scope": story.out_of_scope or _NO_RESPONSE,
    }
    return "\n\n".join(f"### {SECTIONS[k]}\n\n{v.strip()}" for k, v in parts.items()) + "\n"


def issue_title(story: Story) -> str:
    return TITLE_PREFIX + strip_title_prefix(story.title)


def strip_title_prefix(title: str) -> str:
    return re.sub(r"^\s*\[Story\]:?\s*", "", title).strip()


def split_sections(body: str) -> dict[str, str]:
    """Map section key -> raw text for every known heading present in the body."""
    by_label = {label.lower(): key for key, label in SECTIONS.items()}
    found: dict[str, str] = {}
    matches = list(_HEADING.finditer(body or ""))
    for i, m in enumerate(matches):
        key = by_label.get(m.group(1).strip().lower())
        if key is None:
            continue
        end = matches[i + 1].start() if i + 1 < len(matches) else len(body)
        text = body[m.end() : end].strip()
        if text and text != _NO_RESPONSE:
            found[key] = text
    return found


def missing_sections(body: str) -> list[str]:
    found = split_sections(body)
    return [SECTIONS[k] for k in REQUIRED if k not in found]


def _as_list(text: str) -> list[str]:
    items = [m.group(1) for line in text.splitlines() if (m := _LIST_ITEM.match(line))]
    if items:
        return items
    return [line.strip() for line in text.splitlines() if line.strip()]


def parse_depends_on(body: str) -> list[int]:
    text = split_sections(body).get("depends_on", "")
    return sorted({int(n) for n in _ISSUE_REF.findall(text)})


def story_from_issue(title: str, body: str) -> Story:
    """Parse an issue into a Story. Raises ValueError listing missing required sections."""
    missing = missing_sections(body)
    if missing:
        raise ValueError("Missing sections: " + ", ".join(missing))
    s = split_sections(body)
    return Story(
        title=strip_title_prefix(title),
        user_story=s["user_story"],
        requirements=_as_list(s["requirements"]),
        user_flow=s["user_flow"],
        acceptance_criteria=_as_list(s["acceptance_criteria"]),
        testing=s["testing"],
        depends_on=parse_depends_on(body),
        out_of_scope=s.get("out_of_scope"),
    )


def story_as_prompt(story: Story) -> str:
    """Compact text form of a story for agent prompts."""
    return f"# {story.title}\n\n" + render_issue_body(story)
