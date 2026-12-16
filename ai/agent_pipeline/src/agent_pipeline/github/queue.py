"""Picks the next story to build: oldest first, priority first, dependencies respected."""

from __future__ import annotations

import logging
from typing import Any

from ..story_format import parse_depends_on
from . import labels
from .client import GitHubClient

log = logging.getLogger(__name__)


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
    running = github.list_issues([labels.IN_PROGRESS])
    if running:
        log.info("Waiting: #%s is already in progress (one story at a time).",
                 running[0]["number"])
        return None
    ready = ordered_ready_issues(github, story_labels)
    if not ready:
        _log_empty_queue(github, story_labels)
        return None
    for issue in ready:
        blockers = blocking_dependencies(github, issue)
        if not blockers:
            return issue
        log.info("Skipping #%s: blocked by open issue(s) %s.", issue["number"],
                 ", ".join(f"#{n}" for n in blockers))
    log.info("Every ready story is blocked by open dependencies.")
    return None


def _log_empty_queue(github: GitHubClient, story_labels: list[str] | tuple[str, ...]) -> None:
    unmatched = [i["number"] for i in github.list_issues([labels.READY])]
    if unmatched:
        log.info("Issue(s) %s are labelled %s but have none of the story labels %s.",
                 ", ".join(f"#{n}" for n in unmatched), labels.READY, list(story_labels))
    else:
        log.info("No issues are labelled %s.", labels.READY)


def claim(github: GitHubClient, number: int) -> None:
    labels.set_state(github, number, labels.IN_PROGRESS)
