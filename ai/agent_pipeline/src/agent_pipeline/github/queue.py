"""Picks the next story to build: oldest first, priority first, dependencies respected."""

from __future__ import annotations

from typing import Any

from ..story_format import parse_depends_on
from . import labels
from .client import GitHubClient


def _label_names(issue: dict[str, Any]) -> set[str]:
    return {lbl["name"] if isinstance(lbl, dict) else lbl for lbl in issue.get("labels", [])}


def ordered_ready_issues(github: GitHubClient,
                         story_labels: list[str] | tuple[str, ...] = (labels.STORY,),
                         ) -> list[dict[str, Any]]:
    # GitHub ANDs label filters, so ask once per story label and merge.
    by_number = {i["number"]: i for lbl in story_labels
                 for i in github.list_issues([lbl, labels.READY])}
    return sorted(
        by_number.values(),
        key=lambda i: (labels.PRIORITY_HIGH not in _label_names(i), i["number"]),
    )


def blocking_dependencies(github: GitHubClient, issue: dict[str, Any]) -> list[int]:
    return [n for n in parse_depends_on(issue.get("body") or "")
            if github.get_issue(n)["state"] != "closed"]


def next_issue(github: GitHubClient,
               story_labels: list[str] | tuple[str, ...] = (labels.STORY,),
               ) -> dict[str, Any] | None:
    """Return the next issue to work on, or None when nothing is ready.

    Does not claim it. Call :func:`claim` before starting work.
    """
    if github.list_issues([labels.IN_PROGRESS]):
        return None  # one story at a time
    for issue in ordered_ready_issues(github, story_labels):
        if not blocking_dependencies(github, issue):
            return issue
    return None


def claim(github: GitHubClient, number: int) -> None:
    labels.set_state(github, number, labels.IN_PROGRESS)
