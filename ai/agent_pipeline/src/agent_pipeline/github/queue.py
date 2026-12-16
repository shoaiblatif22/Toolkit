"""Picks the next story to build: oldest first, priority first, dependencies respected."""

from __future__ import annotations

from typing import Any

from ..story_format import parse_depends_on
from . import labels
from .client import GitHubClient


def _label_names(issue: dict[str, Any]) -> set[str]:
    return {lbl["name"] if isinstance(lbl, dict) else lbl for lbl in issue.get("labels", [])}


def ordered_ready_issues(github: GitHubClient) -> list[dict[str, Any]]:
    issues = github.list_issues([labels.STORY, labels.READY])
    return sorted(
        issues,
        key=lambda i: (labels.PRIORITY_HIGH not in _label_names(i), i["number"]),
    )


def blocking_dependencies(github: GitHubClient, issue: dict[str, Any]) -> list[int]:
    return [n for n in parse_depends_on(issue.get("body") or "")
            if github.get_issue(n)["state"] != "closed"]


def next_issue(github: GitHubClient) -> dict[str, Any] | None:
    """Return the next issue to work on, or None when nothing is ready.

    Does not claim it. Call :func:`claim` before starting work.
    """
    if github.list_issues([labels.STORY, labels.IN_PROGRESS]):
        return None  # one story at a time
    for issue in ordered_ready_issues(github):
        if not blocking_dependencies(github, issue):
            return issue
    return None


def claim(github: GitHubClient, number: int) -> None:
    labels.set_state(github, number, labels.IN_PROGRESS)
