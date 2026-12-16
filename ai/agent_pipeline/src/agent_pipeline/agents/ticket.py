"""Ticket agent: refines drafts into stories, files them, and checks human-written issues."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from pydantic_ai import Agent, RunContext
from pydantic_ai.messages import ModelMessage
from pydantic_ai.models import Model

from ..github import labels
from ..github.client import GitHubClient
from ..models import RefinedStory, Story, StoryCheck
from ..prompts import load_prompt
from ..story_format import issue_title, missing_sections, render_issue_body, story_from_issue


@dataclass
class TicketDeps:
    github: GitHubClient | None = None


refine_agent = Agent(
    output_type=RefinedStory,
    deps_type=TicketDeps,
    instructions=load_prompt("ticket"),
    name="ticket_refine",
)

check_agent = Agent(
    output_type=StoryCheck,
    instructions=load_prompt("ticket_check"),
    name="ticket_check",
)


@refine_agent.tool
def search_issues(ctx: RunContext[TicketDeps], query: str) -> str:
    """Search existing issues (open and closed) in the repo by keywords."""
    if ctx.deps.github is None:
        return "Issue search is not available."
    items = ctx.deps.github.search_issues(query)
    return "\n".join(f"#{i['number']} [{i['state']}] {i['title']}" for i in items) or "No matches"


def draft_to_prompt(draft: dict[str, Any]) -> str:
    lines = ["Refine this draft story."]
    for key, value in draft.items():
        if value:
            lines.append(f"\n## {key.replace('_', ' ').title()}\n{value}")
    return "\n".join(lines)


def refine_story(
    draft: dict[str, Any] | str,
    model: Model | str,
    *,
    github: GitHubClient | None = None,
    history: list[ModelMessage] | None = None,
    feedback: str | None = None,
) -> tuple[RefinedStory, list[ModelMessage]]:
    """Refine a draft. Pass ``history`` and ``feedback`` to iterate on a previous result."""
    if history:
        prompt = feedback or "Refine the story again."
    else:
        prompt = draft if isinstance(draft, str) else draft_to_prompt(draft)
        if feedback:
            prompt += f"\n\nAuthor's notes:\n{feedback}"
    result = refine_agent.run_sync(prompt, model=model, deps=TicketDeps(github),
                                   message_history=history)
    return result.output, result.all_messages()


def create_story_issue(github: GitHubClient, story: Story, *, ready: bool = True) -> dict[str, Any]:
    """File a story on GitHub. Stories with no open questions go straight to agent:ready."""
    state = labels.READY if ready else labels.TRIAGE
    return github.create_issue(issue_title(story), render_issue_body(story), [labels.STORY, state])


def triage_issue(github: GitHubClient, number: int, model: Model | str) -> StoryCheck:
    """Check a human-written story issue and move it to ready or needs-info."""
    issue = github.get_issue(number)
    body = issue.get("body") or ""
    missing = missing_sections(body)
    if missing:
        check = StoryCheck(
            ready=False,
            problems=[f"Missing section: {m}" for m in missing],
            comment="Thanks for the story. Before the coding agent can pick it up, please fill in: "
            + ", ".join(f"**{m}**" for m in missing)
            + ". Then edit the issue and it will be checked again.",
        )
    else:
        story = story_from_issue(issue["title"], body)
        check = check_agent.run_sync(render_issue_body(story), model=model).output
    github.comment(number, check.comment)
    labels.set_state(github, number, labels.READY if check.ready else labels.NEEDS_INFO)
    return check
